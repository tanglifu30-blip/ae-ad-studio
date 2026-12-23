"""Import a trusted native AEP without translating it to the plugin scene format."""
import json
import math
from pathlib import Path
import re
from urllib.parse import unquote
import uuid

import ae_host
from core import (HOME, Problem, absolute, check_tree, contained, copynew, dump,
                  link, probe, rate, require, safe_parts, sha, video)


IMAGES = set(".png .jpeg .jpg .bmp .tif .tiff .tga .exr .dpx .gif .webp .heic".split())
MEDIA = IMAGES | set((".psd .psb .ai .eps .pdf .mov .mp4 .m4v .avi .mxf .webm "
                      ".wav .mp3 .aac .aif .aiff .m4a .flac .ogg").split())


def _local(path):
    p = absolute(path)
    require(not p.as_posix().startswith("//") and not any(link(x) for x in (*p.parents, p))
            and p.resolve() == p, "须用本机真实路径，不得使用链接或重解析点")
    safe_parts(p.relative_to(p.anchor).as_posix())
    require("%" not in str(p), "路径中的百分号可能被 AE 解释为 URI 转义")
    return p


def _edit(edit_comp, layer, text, fit):
    require(type(fit) is bool, "fit 须为布尔值")
    if edit_comp is None and layer is None and text is None and not fit:
        return None
    require(isinstance(edit_comp, str) and edit_comp.strip() and type(layer) is int and layer >= 1
            and isinstance(text, str) and text.strip() and "\x00" not in text,
            "改稿须提供唯一合成名、从 1 开始的图层编号及非空文字")
    return dict(comp=edit_comp, layer=layer, text=text.replace("\r\n", "\r").replace("\n", "\r"), fit=fit)


def _assets(media):
    files = {}
    seen = set()
    for f in check_tree(media):
        rel = f.relative_to(media).as_posix()
        safe_parts(rel)
        require("%" not in rel and f.suffix.lower() in MEDIA and rel.casefold() not in seen
                and f.resolve().is_relative_to(media), "素材包路径冲突、越界或包含非媒体文件 " + rel)
        with f.open("rb") as stream:
            header = stream.read(24)
        require(header and not header.startswith((b"MZ", b"\x7fELF", b"#!", b"L\0\0\0\x01\x14\x02\0")),
                "拒绝空文件、可执行程序或快捷方式伪装成素材 " + rel)
        seen.add(rel.casefold())
        files[rel] = sha(f)
    return files


def _rows(raw, token):
    tag = token.encode("ascii")
    chunks = re.findall(tag + rb"_(\d+)_(\d+)_([^@]+)@" + tag, raw)
    require(chunks, "AE 缺少本次原生回执")
    chunks.sort(key=lambda c: int(c[0]))
    require(all(i == int(k) and len(chunks) == int(n) for i, (k, n, _) in enumerate(chunks)),
            "回执缺块或重复")
    body = b"".join(c[2] for c in chunks).decode("ascii")
    for line in body.split(":"):
        row = [unquote(field, errors="strict") for field in line.split("|")]
        require(row[0] != "ERROR", "AE 原生接入失败 " + " ".join(row[1:]))
        yield row


def _index(rows, comp, edit):
    comps, files, proxies, target, change = {}, [], [], None, None
    for r in rows:
        if r[0] == "C":
            key = int(r[1])
            require(key not in comps, "重复的原生合成标识")
            comps[key] = dict(id=key, name=r[2], width=int(r[3]), height=int(r[4]), duration=float(r[5]),
                              fps=float(r[6]), frames=round(float(r[5])*float(r[6])),
                              layer_count=int(r[7]), markers=int(r[8]), layers=[])
        elif r[0] == "L":
            layers = comps[int(r[1])]["layers"]
            require(int(r[2]) == len(layers)+1, "图层回执不连续")
            layers.append(dict(index=int(r[2]), name=r[3], kind=r[4], source_id=int(r[5]) or None,
                in_point=float(r[6]), out_point=float(r[7]), locked=r[8]=="1", is_text=r[9]=="1",
                static_editable=r[10]=="1", text=r[11] if r[9]=="1" else None, keys=int(r[12]),
                expressions=int(r[13]), active_expressions=int(r[14]), markers=int(r[15]), unreadable=int(r[16])))
        elif r[0] == "F":
            files.append(dict(id=int(r[1]), name=r[2], path=r[3], width=int(r[4]), height=int(r[5]),
                              duration=float(r[6]), fps=float(r[7]), still=r[8]=="1",
                              loop=int(r[9]) if len(r)>9 else None))
        elif r[0] == "P":
            proxies.append(dict(id=int(r[1]), path=r[2], still=r[3]=="1"))
        elif r[0] == "E":
            require(edit and r[2] == edit["text"] and r[1] != r[2], "文字变更未能回读确认")
            change = dict(comp=edit["comp"], layer=edit["layer"], before=r[1], after=r[2],
                          font_size_before=float(r[3]), font_size_after=float(r[4]),
                          bounds_before=list(map(float, r[5:7])), bounds_after=list(map(float, r[7:9])),
                          fit=edit["fit"], readback=True)
        elif r[0] == "R":
            target, relinked, items = map(int, r[1:])
        else:
            raise Problem("无法识别原生回执")
    require(target in comps and comps[target]["name"] == comp and bool(change) == bool(edit)
            and all(c["layer_count"] == len(c["layers"]) for c in comps.values()), "目标合成或图层回执不完整")
    if edit:
        matches = [c for c in comps.values() if c["name"] == edit["comp"]]
        require(len(matches)==1 and len(matches[0]["layers"]) >= edit["layer"]
                and matches[0]["layers"][edit["layer"]-1]["text"] == edit["text"], "文字索引回读不一致")
        _check_edit_path(comps, target, matches[0]["id"])
    layers = [l for c in comps.values() for l in c["layers"]]
    summary = dict(items=items, comps=len(comps), layers=len(layers), text=sum(l["is_text"] for l in layers),
                   footage=len(files), proxies=len(proxies), relinked=relinked, missing=0, outside=0,
                   comp_markers=sum(c["markers"] for c in comps.values()))
    for k in ("keys", "expressions", "active_expressions", "markers", "unreadable"):
        summary[k] = sum(l[k] for l in layers)
    return dict(format="ae-ad-studio/native-index/1", reconstructable=False,
                target={k:v for k,v in comps[target].items() if k!="layers"}, summary=summary,
                comps=list(comps.values()), footage=files, proxies=proxies, edit=change)


def _check_edit_path(comps, target, edited):
    incoming = {cid: [] for cid in comps}
    for cid, comp in comps.items():
        for layer in comp["layers"]:
            source = layer["source_id"]
            if source in incoming:
                incoming[source].append(cid)
            if target != edited:
                require(not layer["expressions"] and not layer["unreadable"], "跨合成存在无法确认的表达式依赖")
    require(not incoming[target], "目标合成本身被其他分支引用")
    visited = set()
    while edited != target:
        parents = incoming.get(edited, [])
        require(edited not in visited and len(parents)==1, "改稿合成不可达或被多个分支共享")
        visited.add(edited)
        edited = parents[0]


def _used(index, files):
    used = set()
    for item in index["footage"] + index["proxies"]:
        rel = item["path"]
        require(rel in files, "素材不在显式提供的目录中")
        used.add(rel)
        suffix = Path(rel).suffix.lower()
        require(item["still"] or suffix not in {".psd", ".psb", ".ai", ".eps", ".pdf"},
                "无法安全确认分层图像的序列范围")
        if not item["still"] and suffix in IMAGES:
            m = re.fullmatch(r"(.*?)([0-9]+)(\.[^./]+)", rel)
            duration, fps = item.get("duration"), item.get("fps")
            require(m and suffix not in (".gif", ".webp", ".heic") and item.get("loop")==1
                    and duration and duration>0 and fps and fps>0 and math.isfinite(duration*fps),
                    "无法确定序列首帧、帧率、时长或循环方式")
            count = round(duration * fps)
            require(2 <= count <= len(files) and abs(count-duration*fps) < 0.0001, "序列帧数缺失或非整数")
            start, width = int(m[2]), len(m[2])
            for frame in range(start, start+count):
                name = m[1] + str(frame).zfill(width) + m[3]
                require(name in files, "序列缺帧 " + name)
                used.add(name)
    return used


def intake(aep, media, reference, comp, output, *, edit_comp=None, layer=None, text=None, fit=False):
    """Copy authorized local inputs, open only the duplicate, and save/reopen it in a fresh AE."""
    src, media, ref, out = map(_local, (aep, media, reference, output))
    require(src.is_file() and src.suffix.lower()==".aep" and media.is_dir()
            and ref.is_file() and ref.suffix.lower() in (".mp4", ".mov", ".m4v"), "须提供可信 AEP、素材目录及成片")
    require(not out.exists() and not out.is_relative_to(media), "请指定素材目录以外的全新输出目录")
    require(isinstance(comp, str) and comp.strip(), "须指定目标合成名")
    change = _edit(edit_comp, layer, text, fit)
    files = _assets(media)
    host = ae_host.host()
    before, film_hash = sha(src), sha(ref)
    v = video(probe(ref, count=True))
    film = dict(sha256=film_hash, width=v["width"], height=v["height"],
                fps=rate(v["avg_frame_rate"]), frames=int(v["nb_read_frames"]))
    out.mkdir(parents=True)
    bundle = contained(out, "AE")
    bundle.mkdir()
    box = contained(bundle, "Media")
    box.mkdir()
    for rel, expected in files.items():
        require(sha(copynew(contained(media, rel), contained(box, rel)))==expected, "复制素材时源文件发生变化")
    clone = copynew(src, contained(bundle, "Input.aep"))
    staged = contained(bundle, "Staged.aep")
    proof = contained(out, "native-receipt.aep")
    token = "NI" + uuid.uuid4().hex
    payload = dict(src=clone.as_posix(), dst=staged.as_posix(), media=box.as_posix(), proof=proof.as_posix(),
                   mediaName=media.name, comp=comp, files=list(files), token=token, edit=change)
    body = (HOME/"templates/native_intake.jsx").read_text("utf-8-sig")
    script = contained(out, "native-run.jsx")
    with script.open("x", encoding="utf-8-sig") as f:
        f.write(body.replace("/*INPUT*/", json.dumps(payload, ensure_ascii=True, allow_nan=False)))
    code = ae_host.invoke([host/"AfterFX.com", "-m", "-r", script], out)
    require(code==0 and proof.is_file() and not link(proof), "AE 未完成原生检查，保留独立工作区")
    index = _index(_rows(proof.read_bytes(), token), comp, change)
    require(staged.is_file() and not link(staged) and sha(src)==sha(clone)==before and sha(ref)==film_hash,
            "未取得原生副本或源文件校验不一致")
    used = _used(index, files)
    require(_assets(box)==files and _assets(media)==files, "素材目录在接入期间发生变化")
    for rel in set(files)-used:
        contained(box, rel).unlink()
    index.update(reference=film, media_sha256={name:files[name] for name in sorted(used)},
                 source_sha256=before, aep_sha256=sha(staged), opened_after_save=True, source_unchanged=True)
    index["summary"]["files"] = len(used)
    report = dump(contained(out, "native-index.json"), index, new=True)
    for p in (proof, script, clone):
        require(not link(p), "工作区路径变化")
        p.unlink()
    final = contained(bundle, "Master.aep")
    require(not final.exists(), "禁止覆盖已有工程")
    staged.rename(final)
    return dict(aep=str(final), index=str(report), target=index["target"], summary=index["summary"],
                edit=index["edit"], source_unchanged=True, opened_after_save=True, reference=film)
