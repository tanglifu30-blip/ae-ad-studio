"""Direct a local IndexTTS2 performance. The script never discovers voices or reads feedback."""
import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import wave

ORDER = ("happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm")
PLAN = {"script", "mode", "beats"}
BEAT = {"text", "intent", "vector", "pause_ms", "gain_db", "pace", "seed"}
RATE = 48000
# Scan positions, not a list of words. Include ideographic zero and supplementary Han.
HAN = re.compile(r"[\u3007\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ee5f"
                 r"\U0002f800-\U0002fa1f\U00030000-\U0003347f]")


class PlanError(ValueError):
    """Only hard-coded messages, no user data."""


class ContextError(PlanError):
    """Stopped before the engine was loaded."""


def require(ok, reason):
    if not ok:
        raise PlanError(reason)


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 字段重复")
    return dict(pairs)


def read(path, *, limit=256000):
    require(path.is_file() and path.stat().st_size <= limit, f"需要不超过 {limit//1000} KB 的本地清单")
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def save(path, data):
    with path.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")


def unit(x, low, high):
    return type(x) in (float, int) and low <= x <= high


def string(s, size):
    return type(s) is str and 0 < len(s) <= size and s.strip() == s and all(c.isprintable() for c in s)


def syllables(word, pinyin):
    require(type(word) is str and 1 <= len(word) <= 12 and all(HAN.fullmatch(c) for c in word),
            "标注需对应一至十二个连续汉字")
    require(type(pinyin) is str and 0 < len(pinyin) <= 96, "需逐字指定带调拼音")
    tokens = pinyin.split(" ")
    require(len(tokens) == len(word) and all(re.fullmatch(r"[A-Z]{1,6}[1-5]", token) for token in tokens),
            "每个汉字一个大写拼音和声调数字，音节之间用单个空格")
    return tokens


def spoken(beat):
    """Use per-occurrence pronunciation cues only on the synthesis branch."""
    src = beat["text"]
    readings = beat.get("readings", [])
    require(type(readings) is list and len(readings) <= 24, "请逐个标明需要核音的词")
    pos, parts, tones = 0, [], []
    for item in readings:
        require(type(item) is dict and item.keys() == {"at", "word", "pinyin"}, "检查读音标注字段")
        at, word, pinyin = item["at"], item["word"], item["pinyin"]
        units = syllables(word, pinyin)
        require(type(at) is int and pos <= at < len(src) and src.startswith(word, at),
                "读音位置须顺序排列、不重叠，并与本段原词完全一致")
        parts.extend((" " if tones and pos == at else src[pos:at], pinyin))
        tones.extend(units)
        pos = at+len(word)
    require(len(tones) <= 24, "单段拼音过多，请缩短意群")
    return "".join(parts)+src[pos:], tones


def input_digest(beat):
    text, _ = spoken(beat)
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def verify_tokens(model, beat):
    text, expected = spoken(beat)
    if not expected:
        return
    # Check the loaded model instead of trusting a separate vocabulary download.
    expected = [model.normalizer.correct_pinyin(token) for token in expected]
    tokens = model.tokenizer.tokenize(text)
    found = [token for token in tokens if re.fullmatch(r"[A-Z]{1,6}[1-5]", token)]
    ids = model.tokenizer.convert_tokens_to_ids(tokens)
    require(found == expected and len(ids) == len(tokens) and model.tokenizer.unk_token_id not in ids,
            "本机分词结果未完整识别目标读音，请核对带调拼音和上下文")


def suggest(plan):
    """Only surface exact matches in an optional local glossary. Never rewrite a script."""
    verify(plan)
    root = local_hint().parent
    path = root/"voice-readings.json"
    if not path.exists():
        return dict(configured=False, matches=[])
    require(path.is_file() and path.resolve() == path and not path.is_symlink() and
            path.stat().st_nlink == 1 and path.stat().st_size <= 16384, "检查本机读音表")
    entries = read(path)
    require(type(entries) is dict and len(entries) <= 128, "本机读音表应为词和带调拼音的映射")
    result = []
    for word, pinyin in entries.items():
        syllables(word, pinyin)
        for index, beat in enumerate(plan["beats"], 1):
            start = 0
            while (at := beat["text"].find(word, start)) >= 0:
                require(len(result) < 500, "读音候选过多，请分批核对")
                result.append(dict(segment=index, at=at, word=word, pinyin=pinyin))
                start = at+1
    result.sort(key=lambda row:(row["segment"],row["at"],-len(row["word"])))
    return dict(configured=True, matches=result)


def verify(plan):
    require(type(plan) is dict and plan.keys() == PLAN and plan["mode"] in ("arc", "steady"), "检查计划与表演模式")
    beats = plan["beats"]
    require(type(beats) is list and 1 <= len(beats) <= 100, "按意群划分一到一百段")
    for row in beats:
        require(type(row) is dict and row.keys() in (BEAT, BEAT | {"readings"}), "每段须有正文、表演意图、情绪向量、停顿、增益、语速和种子")
        require(string(row["text"], 90) and re.search(r"\w", row["text"]) and
                string(row["intent"], 90), "每段需有可读正文与独立表演意图")
        spoken(row)
        v = row["vector"]
        require(type(v) is list and len(v) == 8 and all(unit(x, 0, 1) for x in v) and 0 < sum(v) <= 1.5,
                "使用八维非负权重，单项不超过一，总和大于零且不超过一点五")
        require(type(row["pause_ms"]) is int and 0 <= row["pause_ms"] <= 3000 and
                unit(row["gain_db"], -6, 4) and unit(row["pace"], .93, 1.07), "检查停顿、音量或语速")
        require(type(row["seed"]) is int and 0 <= row["seed"] < 2**31, "随机种子无效")
    require(plan["script"] == "".join(row["text"] for row in beats), "各段拼接后与锁定的口播不符")
    vectors = [row["vector"] for row in beats]
    spread = max(sum(abs(a-b) for a,b in zip(x,y)) for x in vectors for y in vectors)
    if plan["mode"] == "arc":
        require(len(beats) >= 2 and len(set(r["intent"] for r in beats)) > 1 and spread >= .25,
                "情绪转折不清楚，请重新导演。明确要求克制或单句时可用 steady")
    return dict(segments=len(beats), mode=plan["mode"], order=ORDER, requested_span=round(spread, 3),
                reading_count=sum(len(b.get("readings", [])) for b in beats), requires_listening=True)


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def preflight(plan):
    """Provide the host with the entire script, even with zero local matches."""
    verify(plan)
    lines = []
    for n, beat in enumerate(plan["beats"], 1):
        text = beat["text"]
        han = "".join(HAN.findall(text))
        lines.append(dict(segment=n, text=text, intent=beat["intent"], han=han,
                          fixed=beat.get("readings", [])))
    count = sum(len(line["han"]) for line in lines)
    request = dict(schema="context-1", script=plan["script"], lines=lines, han_count=count,
                   hints=suggest(plan)["matches"] if count else [])
    return dict(request, context_id=fingerprint(request), needs_review=bool(count))


def read_line(line, choice):
    n = line["segment"]
    require(type(choice) is dict and choice.keys() == {"segment", "han", "tones"} and
            type(choice["segment"]) is int and choice["segment"] == n and choice["han"] == line["han"],
            f"第 {n} 段缺失、错序或汉字与原文不符")
    tones = choice["tones"]
    require(type(tones) is str, f"第 {n} 段需要逐字拼音")
    tokens = tones.split(" ") if tones else []
    require(len(tokens) == len(line["han"]), f"第 {n} 段须按 han 逐字核读，每字一音")
    decisions = {}
    for match, token in zip(HAN.finditer(line["text"]), tokens):
        at = match.start()
        require(token != "?", f"第 {n} 段位置 {at} 读音未决，请先核对语境或专名依据")
        require(re.fullmatch(r"(?:[a-z]{1,6}|[A-Z]{1,6})[1-5]", token),
                f"第 {n} 段位置 {at} 须给出带调拼音，目标音用大写")
        decisions[at] = token
    fixed = set()
    for item in line["fixed"]:
        for at, sound in enumerate(item["pinyin"].split(), item["at"]):
            require(decisions[at].upper() == sound, f"第 {n} 段位置 {at} 与已明确的读音冲突")
            fixed.add(at)
    return decisions, fixed


def direct_readings(plan, review):
    """Compile the host AI's contextual choices, without running another model or rewriting copy."""
    packet = preflight(plan)
    if not packet["needs_review"] and review is None:
        return plan, None
    require(review is not None, "录音前须运行 preflight，由视频创意按全文判音并提供 --review")
    require(type(review) is dict and review.keys() == {"context_id", "lines"} and
            review["context_id"] == packet["context_id"], "全文、语境或读音依据发生变化，请重新 preflight 判音")
    rows = review["lines"]
    require(type(rows) is list and len(rows) == len(packet["lines"]), "判音必须覆盖全部意群")
    checks = [read_line(line, row) for line, row in zip(packet["lines"], rows)]
    # A hint supplies a position, never a pronunciation. Different contextual
    # choices for the same character also pin every occurrence across beats.
    marked = set()
    for hint in packet["hints"]:
        marked.update((hint["segment"], hint["at"]+offset) for offset in range(len(hint["word"])))
    varied, first = set(), {}
    for line, (sounds, fixed) in zip(packet["lines"], checks):
        for at, token in sounds.items():
            char = line["text"][at]
            if first.setdefault(char, token.upper()) != token.upper():
                varied.add(char)
    beats = []
    for beat, line, (sounds, fixed) in zip(plan["beats"], packet["lines"], checks):
        pins = list(line["fixed"])
        for at, token in sounds.items():
            char = beat["text"][at]
            if at not in fixed and (token.isupper() or char in varied or (line["segment"], at) in marked):
                pins.append(dict(at=at, word=char, pinyin=token.upper()))
        beats.append(dict(beat, readings=sorted(pins, key=lambda item: item["at"])) if pins else dict(beat))
    directed = dict(plan, beats=beats)
    verify(directed)
    receipt = dict(context_id=packet["context_id"], reviewed_han=packet["han_count"],
                   pinned_han=sum(len(spoken(beat)[1]) for beat in beats),
                   review_sha256=fingerprint(review), directed_sha256=direction_digest(directed))
    return directed, receipt


def direction_digest(plan):
    return fingerprint([[beat["text"], beat["intent"], beat.get("readings", [])] for beat in plan["beats"]])


def effective(model, vector):
    # Use this engine's calibration once. Multiplying by emo_alpha again blunts contrasts.
    normalized = model.normalize_emo_vec(list(vector), apply_bias=True)
    require(len(normalized) == len(ORDER) and all(unit(x, 0, 1) for x in normalized) and
            0 < sum(normalized) <= .80001, "本地引擎的向量标定与预期不同")
    return list(normalized)


def voice_args(beat, weights, speaker, dest):
    return dict(spk_audio_prompt=str(speaker), output_path=str(dest), text=spoken(beat)[0],
                emo_vector=weights, emo_alpha=1.0, use_emo_text=False, use_random=False,
                temperature=.77, top_p=.85, top_k=34, num_beams=2, max_mel_tokens=1100,
                interval_silence=100, verbose=False)


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def synthesize(plan, speaker, dest, engine, takes, compare, *, review=None):
    try:
        plan, receipt = direct_readings(plan, review)
    except PlanError as exc:
        raise ContextError(str(exc)) from exc
    require(speaker.is_file() and speaker.suffix.lower() == ".wav", "指定已获授权的本地 WAV 参考音色")
    require((engine/"indextts/infer_v2.py").is_file() and (engine/"checkpoints/config.yaml").is_file(),
            "请使用你信任的 IndexTTS2 安装目录")
    require(engine not in dest.parents and dest != engine, "请把输出写在引擎目录之外")
    require(shutil.which("ffmpeg"), "请先准备好 FFmpeg")
    dest.mkdir()
    weights = engine / "checkpoints"
    cache = engine / ".huggingface"
    with tempfile.TemporaryDirectory(dir=dest, prefix=".working-") as scratch:
        original = Path.cwd()
        try:
            os.chdir(scratch)
            sys.path.insert(0, str(engine))
            sys.path.append(str(engine/"indextts"))
            env = dict(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                       MODELSCOPE_OFFLINE="1", TOKENIZERS_PARALLELISM="false", DO_NOT_TRACK="1")
            if (cache/"hub").is_dir():
                env.update(HF_HOME=str(cache), HF_HUB_CACHE=str(cache/"hub"), HUGGINGFACE_HUB_CACHE=str(cache/"hub"))
            os.environ.update(env)
            with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                import huggingface_hub.constants
                import torch
                import numpy as np
                from indextts.infer_v2 import IndexTTS2
                os.environ.update(env)
                cuda = torch.cuda.is_available()
                model = IndexTTS2(cfg_path=str(weights/"config.yaml"), model_dir=str(weights), use_fp16=cuda,
                                  device="cuda:0" if cuda else "cpu", use_deepspeed=False, use_cuda_kernel=False)
            for beat in plan["beats"]:
                verify_tokens(model, beat)
            tuned = [effective(model, row["vector"]) for row in plan["beats"]]
            if plan["mode"] == "arc":
                require(max(sum(abs(a-b) for a,b in zip(x,y)) for x in tuned for y in tuned) >= .18,
                        "引擎校准后的段落缺少情绪变化")
            jobs = []
            passes = list(range(1, takes+1)) + ([0] if compare else [])
            for take in passes:
                for i, beat in enumerate(plan["beats"], 1):
                    key = f"{take}-{i:03}.wav"
                    out = dest / key
                    seed = beat["seed"] + max(0, take-1) * 1009
                    params = tuned[i-1] if take else None
                    require(not out.exists(), "不覆盖录音")
                    random.seed(seed)
                    np.random.seed(seed)
                    torch.manual_seed(seed)
                    with torch.inference_mode(), open(os.devnull, "w") as quiet, \
                            contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                        model.infer(**voice_args(beat, params, speaker, out))
                    require(out.is_file() and out.stat().st_size > 2000, "引擎没有生成有效音频")
                    jobs.append(dict(file=key, seed=seed, weights=params, sha256=digest(out),
                                     input_sha256=input_digest(beat)))
                    print(f"take={take} beat={i}/{len(tuned)}", file=sys.stderr, flush=True)
            manifest = dict(plan=plan, jobs=jobs)
            if receipt:
                manifest["context_review"] = receipt
            save(dest/"takes.json", manifest)
        finally:
            os.chdir(original)


def process(path, beat, np):
    binary = shutil.which("ffmpeg")
    require(binary, "分段整音需要 FFmpeg")
    # Apply a small duration correction only when requested. Pitch stays unchanged.
    args = [binary, "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE)]
    if beat["pace"] != 1:
        args += ["-af", "atempo="+str(beat["pace"])]
    args += ["-f", "f32le", "-"]
    data = subprocess.run(args, capture_output=True, timeout=45, check=True).stdout
    audio = np.frombuffer(data, "<f4").copy()
    require(RATE//6 < len(audio) <= RATE*65 and np.isfinite(audio).all(), "片段时长或样值异常")
    hop = RATE//200
    blocks = audio[:len(audio)//hop*hop].reshape(-1, hop)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    peak = float(max(rms))
    require(peak > .001, "检测到空录音")
    hot = np.flatnonzero(rms > max(.0004, peak * .012))
    first = max(0, (int(hot[0])-7)*hop)
    end = min(len(audio), (int(hot[-1])+1+12)*hop)
    active = float(np.sqrt(np.mean(rms[rms > peak*.09] ** 2)))
    gain = min(10 ** ((-18 + beat["gain_db"])/20)/active, .84/float(np.max(np.abs(audio))))
    source_clips = int(np.sum(np.abs(audio) >= .9999))
    audio = audio[first:end] * gain
    fade = min(len(audio)//4, round(.007*RATE))
    audio[:fade] *= np.linspace(0, 1, fade)
    audio[-fade:] *= np.linspace(1, 0, fade)
    return audio, dict(trim_head_ms=round(first*1000/RATE), source_hot_samples=source_clips,
                       peak_db=round(20*math.log10(float(np.max(np.abs(audio)))), 2),
                       active_db=round(20*math.log10(active*gain), 2))


def write_wav(path, data, np):
    require(not path.exists(), "不覆盖已有音频")
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        wav.writeframes(np.rint(data*32767).astype("<i2").tobytes())


def read_takes(folder):
    # 100 beats, 24 pinned syllables per beat and up to four passes can exceed the input limit.
    return read(folder/"takes.json", limit=1024000)


def assemble(folder, dest, choices=None, *, baseline=False, starts=None, end_ms=None):
    import numpy as np
    spec = read_takes(folder)
    plan = spec["plan"]
    report = verify(plan)
    if "context_review" in spec:
        receipt = spec["context_review"]
        require(type(receipt) is dict and receipt.get("directed_sha256") == direction_digest(plan),
                "配音上下文或读音已改变，请重新判音录制")
        report["context_review"] = receipt
    count = report["segments"]
    if choices is None:
        choices = [0 if baseline else 1] * count
    require(len(choices) == count and all(type(v) is int and (v == 0 if baseline else 1 <= v <= 3) for v in choices),
            "每个意群须选一条实际存在的录音")
    if starts is not None:
        require(len(starts)==count and all(type(v) is int and 0<=v<=3600000 for v in starts)
                and all(a<b for a,b in zip(starts,starts[1:])), "每段需有按时间递增的入点")
    if end_ms is not None:
        require(starts is not None and type(end_ms) is int and starts[-1]<end_ms<=3600000, "请指定完整时间表与片尾")
    jobs = {item["file"]:item for item in spec["jobs"]}
    require(len(jobs) == len(spec["jobs"]), "录音清单重复")
    dest.mkdir()
    current = 0
    rows = []
    with wave.open(str(dest/"voice.wav"), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        for index,(beat,take) in enumerate(zip(plan["beats"],choices),1):
            raw = folder / f"{take}-{index:03}.wav"
            job = jobs.get(raw.name)
            require(job and raw.resolve()==raw and raw.is_file() and raw.stat().st_size <= 30000000
                    and job["sha256"]==digest(raw), "录音缺失或与原始清单不符")
            if beat.get("readings") or "input_sha256" in job:
                require(job.get("input_sha256") == input_digest(beat), "台词或读音改变，请重新生成对应录音")
            audio, stats = process(raw, beat, np)
            if starts is not None:
                start = starts[index-1]*RATE//1000
                gap = start-current
                require(0<=gap<=RATE*30, "指定入点重叠或间隔过长，请重新选段")
                out.writeframes(bytes(gap*2))
                if rows:
                    rows[-1]["pause_ms"]=round(gap*1000/RATE,3)
                current = start
            write_wav(dest/f"{index:03}.wav", audio, np)
            rows.append(dict(index=index, text=beat["text"], intent=beat["intent"] if take else "同音色对照",
                             start_sample=current, end_sample=current+len(audio), take=take, seed=job["seed"],
                             weights=job["weights"], pause_ms=beat["pause_ms"], pace=beat["pace"],
                             gain_db=beat["gain_db"], **stats))
            if beat.get("readings"):
                rows[-1]["readings"] = beat["readings"]
            out.writeframes(np.rint(audio*32767).astype("<i2").tobytes())
            gap = 0 if starts is not None else beat["pause_ms"]*RATE//1000
            if starts is not None:
                rows[-1]["pause_ms"]=0
            out.writeframes(bytes(gap*2))
            current += len(audio)+gap
        if end_ms is not None:
            tail = end_ms*RATE//1000-current
            require(0<=tail<=RATE*30, "尾句超出时长或留白过多，禁止截断")
            out.writeframes(bytes(tail*2))
            rows[-1]["pause_ms"]=round(tail*1000/RATE,3)
            current+=tail
    with wave.open(str(dest/"voice.wav"), "rb") as wav:
        require(wav.getnframes()==current and wav.getframerate()==RATE, "拼接时长不符")
    report.update(sample_rate=RATE, samples=current, baseline=baseline, seconds=round(current/RATE, 4),
                  sha256=digest(dest/"voice.wav"), review_hot_segments=[r["index"] for r in rows if r["source_hot_samples"]])
    save(dest/"timing.json", dict(report, beats=rows))
    return report


def local_hint():
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home()/".local"/"state")/"AE-Ad-Studio"/"voice-engine.json"


def locate():
    path = local_hint()
    if not path.exists():
        return {"state":"not_configured"}
    require(not path.is_symlink() and path.stat().st_nlink == 1, "引擎配置不是独立文件")
    value = read(path)
    require(type(value) is dict and value.keys()=={"home","adapter_sha256"} and type(value["home"]) is str,
            "本机引擎配置无效")
    root = Path(value["home"])
    require(root.is_absolute() and root.resolve() == root and not str(root).startswith(("\\\\","//")),
            "指定可信的本机目录")
    if not (root/"indextts/infer_v2.py").is_file() or not (root/"checkpoints/config.yaml").is_file():
        return {"state":"missing"}
    if digest(root/"indextts/infer_v2.py") != value["adapter_sha256"]:
        return {"state":"changed"}
    binary = root/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    return {"state":"configured","home":str(root),"python":str(binary) if binary.is_file() else None}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("locate", allow_abbrev=False)
    for name in ("check","suggest","preflight","render","assemble"):
        parser = sub.add_parser(name, allow_abbrev=False)
        parser.add_argument("source", type=Path)
        if name in ("check", "render"):
            parser.add_argument("--review", type=Path, help="本次 preflight 对应的逐字判音 JSON")
        if name in ("render", "assemble"):
            parser.add_argument("--out", type=Path, required=True)
        if name=="render":
            parser.add_argument("--engine", type=Path, required=True)
            parser.add_argument("--speaker", type=Path, required=True)
            parser.add_argument("--takes", type=int, choices=(1,2,3), default=1)
            parser.add_argument("--compare", action="store_true")
        if name=="assemble":
            parser.add_argument("--pick", type=int, required=True, nargs="+")
            parser.add_argument("--starts-ms", type=int, nargs="+")
            parser.add_argument("--end-ms", type=int)
    args=cli.parse_args(argv)
    if args.action=="locate":
        return locate()
    source=args.source.resolve(strict=True)
    if args.action=="assemble":
        return assemble(source, args.out.resolve(), args.pick, starts=args.starts_ms, end_ms=args.end_ms)
    plan=read(source)
    if args.action=="suggest":
        return suggest(plan)
    if args.action=="preflight":
        return preflight(plan)
    review = read(args.review) if args.review else None
    if args.action=="check":
        if args.review:
            plan, receipt = direct_readings(plan, review)
            return dict(verify(plan), needs_review=False, context_review=receipt,
                        targets=[dict(segment=i, **mark) for i, beat in enumerate(plan["beats"], 1)
                                 for mark in beat.get("readings", [])])
        return dict(verify(plan), needs_review=bool(HAN.search(plan["script"])))
    out=args.out.resolve()
    home=args.engine.resolve()
    speaker=args.speaker.resolve()
    synthesize(plan,speaker,out,home,args.takes,args.compare,review=review)
    results={"directed":assemble(out,out/"directed")}
    if args.compare:
        results["control"]=assemble(out,out/"control",baseline=True)
    return results


if __name__=="__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, RuntimeError,
            ImportError, subprocess.SubprocessError, wave.Error) as exc:
        message = str(exc) if isinstance(exc, PlanError) else type(exc).__name__
        if sys.argv[1:2] == ["locate"]:
            prefix = "本机引擎配置检查未通过。"
        elif isinstance(exc, ContextError) or sys.argv[1] in ("check", "preflight", "suggest"):
            prefix = "文字检查未通过，未启动合成。"
        else:
            prefix = "生成未完成，保留已有录音。请检查清单、本地引擎、音色和输出目录。"
        print(prefix, message, file=sys.stderr)
        sys.exit(1)
