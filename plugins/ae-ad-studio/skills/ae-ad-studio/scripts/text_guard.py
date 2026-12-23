"""Conservative layout preflight for normalized 2D comps, before native AE checks.

The bounds are estimates from installed fonts, not AE sourceRectAtTime measurements.
Variants must be the *new* creative_bridge.join result, without inherited comps.
"""
from copy import deepcopy
from functools import lru_cache
from math import ceil, cos, floor, hypot, isfinite, radians, sin
from pathlib import Path
import os
import re

FACES = {
    "MicrosoftYaHei-Bold": "msyhbd.ttc", "MicrosoftYaHei": "msyh.ttc",
    "MicrosoftYaHeiLight": "msyhl.ttc", "SimHei": "simhei.ttf", "SimSun": "simsun.ttc",
    "Impact": "impact.ttf", "ArialMT": "arial.ttf", "Arial-BoldMT": "arialbd.ttf",
    "TimesNewRomanPSMT": "times.ttf", "Calibri": "calibri.ttf", "SegoeUI": "segoeui.ttf",
    "Verdana": "verdana.ttf", "Tahoma": "tahoma.ttf", "Consolas": "consola.ttf",
}
IDENTITY = (1., 0., 0., 1., 0., 0.)


class Review(ValueError):
    pass


@lru_cache(maxsize=64)
def _font(face, size):
    try:
        from PIL import ImageFont
        path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / FACES[face]
        if not path.is_file():
            raise Review("未找到指定字体，需用实际 AE 字体复测")
        return ImageFont.truetype(str(path), size)
    except (KeyError, ImportError, OSError) as exc:
        raise Review("无法可靠度量该字体，请核对字体与 Pillow 安装") from exc


@lru_cache(maxsize=512)
def _measure(face, size, text, tracking):
    if not text.strip() or not 1 <= size <= 2048 or len(text) > 4096:
        raise Review("文字为空或超出可测量范围")
    font = _font(face, ceil(size))
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    missing = bytes(font.getmask("\U0010ffff"))
    for char in set(text) - set("\r\n "):
        mask = bytes(font.getmask(char))
        if char == "\t" or not mask or mask == missing:
            raise Review("文字含缺字或无法确认的字形")
    widths, heights = [], []
    for line in lines:
        x, y, r, b = font.getbbox(line)
        widths.append(max(r-x, font.getlength(line)) + max(0, len(line)-1)*abs(tracking)*size/1000)
        heights.append(b-y)
    return max(widths)*1.04, max(size, max(heights)) + (len(lines)-1)*1.27*size


def _text_rect(layer, size):
    w, h = _measure(layer["font"], size, layer["text"], layer.get("tracking", 0))
    pad = 2 + (layer.get("stroke_width") or 1 if layer.get("stroke") else 0)
    left = {"left": 0, "right": -w, "center": -w/2}.get(layer.get("align"), -w/2)
    return left-pad, -h/2-pad, left+w+pad, h/2+pad


def _keyed(v):
    return isinstance(v, list) and v and isinstance(v[0], list)


def _at(layer, key, frame):
    v = layer[key]
    if not _keyed(v):
        return v
    curve = layer["curve"]
    mode = curve.get(key, "linear") if isinstance(curve, dict) else curve
    value = v[0][1:]
    for a, b in zip(v, v[1:]):
        if frame >= b[0]:
            value = b[1:]
            continue
        if frame > a[0] and mode != "hold":
            if mode != "linear":
                raise Review("缓动轨迹需在 AE 逐帧复核")
            u = (frame-a[0]) / (b[0]-a[0])
            value = [x+u*(y-x) for x, y in zip(a[1:], b[1:])]
        break
    return value[0] if len(value) == 1 else value


def _mul(left, right):
    a,b,c,d,x,y = left
    e,f,g,h,u,v = right
    return a*e+c*f, b*e+d*f, a*g+c*h, b*g+d*h, a*u+c*v+x, b*u+d*v+y


def _transform(layer, frame, anchor=(0, 0)):
    x,y = _at(layer, "p", frame)
    sx,sy = _at(layer, "s", frame)
    r = radians(_at(layer, "r", frame))
    a,b,c,d = cos(r)*sx/100, sin(r)*sx/100, -sin(r)*sy/100, cos(r)*sy/100
    u,v = layer.get("a", anchor)
    return a,b,c,d,x-a*u-c*v,y-b*u-d*v


def _box(matrix, rect):
    a,b,c,d,x,y = matrix
    l,t,r,h = rect
    xy = [(a*u+c*v+x, b*u+d*v+y) for u in (l,r) for v in (t,h)]
    xs,ys = zip(*xy)
    return min(xs), min(ys), max(xs), max(ys)


def _fits(rect, safe):
    return rect[0] >= safe[0] and rect[1] >= safe[1] and rect[2] <= safe[2] and rect[3] <= safe[3]


def _overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _contrast(one, two):
    def luminance(color):
        if not isinstance(color, str) or not re.fullmatch("#[0-9a-fA-F]{6}", color):
            return None
        rgb = [int(color[i:i+2],16)/255 for i in (1,3,5)]
        return sum(w*(x/12.92 if x <= .04045 else ((x+.055)/1.055)**2.4)
                   for w,x in zip((.2126,.7152,.0722),rgb))
    a,b = luminance(one), luminance(two)
    return 0 if a is None or b is None else (max(a,b)+.05)/(min(a,b)+.05)


def _shapes(layer, mat):
    for g in layer["shapes"]:
        if g.get("opacity", 100) <= 0:
            continue
        x,y = g.get("xy", [0,0])
        if g["type"] == "path":
            if g.get("ins") or g.get("outs"):
                yield None, None
                continue
            xs,ys = zip(*g["points"])
            rect = (x+min(xs), y+min(ys), x+max(xs), y+max(ys))
        else:
            w,h = g["size"]
            rect = (x-w/2, y-h/2, x+w/2, y+h/2)
        stroke = g.get("width", 1)/2 if g.get("stroke") else 0
        rect = tuple(v+sign*stroke for v,sign in zip(rect,(-1,-1,1,1)))
        solid = (g["type"] == "rect" and not g.get("radius") and not stroke
                 and g.get("opacity", 100) == 100 and abs(mat[1])+abs(mat[2]) < 1e-8)
        yield _box(mat, rect), g.get("fill") if solid else None


def _fit(layer, placements, safe, minimum):
    """Preserve animation by applying one translation to every position key."""
    start = layer["font_size"]
    for size in [start, *range(ceil(start)-1, max(0, ceil(minimum)-1), -1)]:
        rect = _text_rect(layer, size)
        boxes = [_box(m, rect) for m in placements]
        dx0 = ceil(safe[0]-min(b[0] for b in boxes))
        dx1 = floor(safe[2]-max(b[2] for b in boxes))
        dy0 = ceil(safe[1]-min(b[1] for b in boxes))
        dy1 = floor(safe[3]-max(b[3] for b in boxes))
        if dx0 <= dx1 and dy0 <= dy1:
            dx,dy = max(dx0,min(0,dx1)), max(dy0,min(0,dy1))
            p = layer["p"]
            layer["font_size"] = size
            layer["p"] = ([[t,x+dx,y+dy] for t,x,y in p] if _keyed(p) else [p[0]+dx,p[1]+dy])
            return dict(old_size=start, new_size=size, dx=dx, dy=dy)
    return None


def _scan(doc, j, heads, join_frame, margin, minimum):
    comps = {c["id"]: c for c in doc["comps"]}
    assets = {a["id"]: a for a in doc.get("assets", [])}
    w,h = j["width"], j["height"]
    safe = (ceil(w*margin), ceil(h*margin), floor(w*(1-margin)), floor(h*(1-margin)))
    issues, warnings, tracked, active, fits = {}, {}, set(), set(), {}
    visibility = {}
    checked = 0

    def issue(code, key, f, reason, *, warning=False):
        bucket = warnings if warning else issues
        record = bucket.setdefault((code,key), dict(code=code, comp=key[0], layer=key[1],
                                  frame=f, reason=reason, last_frame=f))
        record["last_frame"] = max(f,record["last_frame"])

    def walk(cid, local, outer, opacity, ancestors, stack, clips):
        protected = heads is not None and f >= join_frame
        if cid in ancestors or len(ancestors) >= 32:
            raise Review("合成嵌套循环或深度超限")
        comp = comps[cid]
        if not 0 <= local < comp["n"]:
            raise Review("文字所在的子合成时间越界")
        for idx, layer in enumerate(comp["layers"]):
            key = (cid, idx)
            if not layer.get("visible",True) or not layer["f"] <= local < layer["t"]:
                continue
            # In the protected body follow only new text and its placements.
            # The inherited master is deliberately outside this variant graph.
            if protected and layer["kind"] != "text" and layer.get("src") not in comps:
                continue
            alpha = opacity * _at(layer,"o",local)/100
            if alpha <= 0 or layer["kind"] == "null":
                continue
            src = layer.get("src")
            asset = assets.get(src,{})
            if asset.get("path","").lower().endswith(".wav"):
                continue
            parent = layer
            seen = {idx}
            mat = IDENTITY
            while "parent" in parent:
                i = parent["parent"]
                if i in seen:
                    raise Review("父级绑定循环")
                seen.add(i)
                parent = comp["layers"][i]
                if parent["kind"] in ("text","src") and "a" not in parent:
                    raise Review("需明确父层锚点后复核")
                mat = _mul(_transform(parent,local), mat)
            prefix = _mul(outer,mat)
            if src in comps:
                child = comps[src]
                p = _mul(prefix, _transform(layer,local,(child["w"]/2,child["h"]/2)))
                if protected and p[0]*p[3] == p[1]*p[2]:
                    continue
                if layer.get("remap") or layer.get("mask") or layer.get("effects"):
                    raise Review("子合成含重映射、遮罩或特效，需实测")
                walk(src, local-layer["start"], p, alpha, ancestors+(cid,), stack,
                     clips+[(p,child["w"],child["h"])])
            elif layer["kind"] == "text":
                active.add(key)
                try:
                    if "a" in layer or any(layer.get(k) for k in ("effects","mask","motion","adjust")):
                        raise Review("自定义文字锚点、遮罩、运动模糊或特效需实测")
                    if layer.get("mode","NORMAL") != "NORMAL":
                        raise Review("非普通文字混合模式需实测")
                    mat = _mul(prefix, _transform(layer,local))
                    size = layer["font_size"]
                    box = _box(mat, _text_rect(layer,size))
                    a,b,c,d,_,_ = mat
                    scale = min(hypot(a,b),hypot(c,d))
                    if protected:
                        if not all(isfinite(v) for v in box):
                            raise Review("保护段文字坐标无效")
                        if a*d == b*c or not _overlap(box,(0,0,w,h)):
                            continue
                        # A child may extend past the join in its own clock
                        # but be clipped by an intermediate composition.
                        for matrix,cw,ch in clips:
                            u,v,s,t,x,y = matrix
                            det = u*t-v*s
                            inv = (t/det,-v/det,-s/det,u/det,(s*y-t*x)/det,(v*x-u*y)/det)
                            if not _overlap(_box(_mul(inv,mat),_text_rect(layer,size)),(0,0,cw,ch)):
                                break
                        else:
                            issue("protected",key,f,"新文字进入保护段")
                        continue
                    if not all(isfinite(v) for v in box) or scale <= 0 or a*d-b*c <= 0:
                        raise Review("文字变换无效、镜像或缩放为零")
                    if size*scale < minimum:
                        issue("too_small",key,f,"文字显示字号过小")
                    visibility.setdefault(key,[]).append((f,alpha))
                    if not _fits(box,safe):
                        issue("unsafe_bounds",key,f,"文字含描边超出安全框")
                    for transform,cw,ch in clips:
                        a,b,c,d,x,y=transform
                        det=a*d-b*c
                        if not det:
                            raise Review("子合成缩放为零")
                        inv=(d/det,-b/det,-c/det,a/det,(c*y-d*x)/det,(b*x-a*y)/det)
                        if not _fits(_box(_mul(inv,mat),_text_rect(layer,size)),(0,0,cw,ch)):
                            issue("comp_clip",key,f,"文字可能被子合成裁切")
                    row = fits.setdefault(key,dict(matrices=[],allowed=True,minimum=minimum))
                    row["matrices"].append(mat)
                    row["minimum"] = max(row["minimum"],minimum/scale)
                    row["allowed"] &= (prefix == IDENTITY and not layer.get("locked")
                                       and "parent" not in layer and not (heads and ancestors))
                    stack.append((box,key,layer))
                except Review as exc:
                    issue("manual_review",key,f,str(exc))
            elif layer["kind"] == "shape":
                for box,solid in _shapes(layer,_mul(prefix,_transform(layer,local))):
                    stack.append((box,None,solid if alpha == 1 else None))
            elif asset.get("size"):
                aw,ah=asset["size"]
                p = _mul(prefix,_transform(layer,local,(aw/2,ah/2)))
                stack.append((_box(p,(0,0,aw,ah)),None,None))
            else:
                stack.append((None,None,None))

    for cid,comp in comps.items():
        for idx,l in enumerate(comp["layers"]):
            if l["kind"] == "text" and l.get("visible",True):
                tracked.add((cid,idx))
    roots = list(heads) if heads is not None else [doc["master"]]
    if not roots or heads is not None and ("master" in doc or not join_frame):
        raise Review("变体必须仅传入新增合成并指定接回帧")
    if tracked:
        for root in roots:
            end = comps[root]["n"]
            if heads is not None:
                if not 0 < join_frame <= end:
                    raise Review("变体接回帧越界")
            for f in range(end):
                stack=[]
                walk(root,f,IDENTITY,1,(),stack,[])
                if heads is not None and f >= join_frame:
                    continue
                checked+=1
                for i,(box,key,l) in enumerate(stack):
                    if key is None:
                        continue
                    for other,k,solid in stack[i+1:]:
                        if other is not None and not _overlap(box,other):
                            continue
                        if k is not None:
                            area = (min(box[2],other[2])-max(box[0],other[0])) * (
                                min(box[3],other[3])-max(box[1],other[1]))
                            smaller = min((b[2]-b[0])*(b[3]-b[1]) for b in (box,other))
                            issue("text_overlap",key,f,"两处文字包围框相交，复核实际字形与转场",
                                  warning=area < .5*smaller)
                        elif solid and _fits(box,other):
                            issue("occlusion",key,f,"文字被上层不透明实色矩形完全覆盖")
                        else:
                            issue("occlusion_review",key,f,"上层素材、描边或转场与文字可能相交，需目审",
                                  warning=True)
                    if l.get("stroke") and _contrast(l["color"],l["stroke"]) >= 3:
                        continue
                    back = next(((r,k,color) for r,k,color in reversed(stack[:i])
                                 if r is None or _overlap(box,r)), None)
                    if back is None:
                        if _contrast(l["color"],"#000000") < 3:
                            issue("low_contrast",key,f,"文字与默认黑底对比度不足")
                        continue
                    r,k,color = back
                    if k is None and (not r or not color or not _fits(box,r)):
                        issue("contrast_review",key,f,"底图对比度不确定，需目审或加对比描边",warning=True)
                    elif k is None and _contrast(l["color"],color)<3:
                        issue("low_contrast",key,f,"文字与实色背景对比度不足")
    if heads is not None:
        # Unplaced, trimmed or disabled subtrees do not appear in this variant.
        tracked.intersection_update(active)
    for key in sorted(tracked-active):
        issue("not_visible",key,0,"文字未在任何有效帧显示")
    for key, times in visibility.items():
        # Short fades at either edge are normal. A layer with no legible hold is not.
        low = [frame for frame, alpha in times if alpha < .35]
        if len(low) == len(times):
            issue("low_opacity",key,low[0],"文字在全部可见帧的透明度均过低")
        elif len(low)*2 > len(times):
            issue("opacity_review",key,low[0],"文字清晰停留时间很短，需目审",warning=True)
    return dict(ok=not issues, issues=list(issues.values()), warnings=list(warnings.values()),
                requires_review=bool(warnings or issues),changes=[], checked_layers=len(tracked),
                checked_frames=checked, safe_box=list(safe), min_font_px=minimum), fits


def guard(doc, j, *, fix=False, heads=None, join_frame=None, margin=.04, min_px=None):
    """Check normalized text. Only commit eligible in-place repairs after a clean rescan.

    Issue layer numbers are zero-based input indices. Frame ranges are inclusive.
    Neither inherited variant layers nor linked baseline compositions are editable.
    """
    try:
        if not 0 <= margin < .5:
            raise Review("安全边距无效")
        minimum = max(12, min(j["width"],j["height"])*.024) if min_px is None else min_px
        if not isfinite(minimum) or minimum <= 0:
            raise Review("最小字号无效")
        heads = tuple(heads) if heads is not None else None
        options = (j,heads,join_frame,margin,minimum)
        result, placements = _scan(doc,*options)
        if not fix or result["ok"]:
            return result
        candidate = deepcopy(doc)
        comps = {c["id"]: c for c in candidate["comps"]}
        changes=[]
        for key,row in placements.items():
            problems = {i["code"] for i in result["issues"] if (i["comp"],i["layer"]) == key}
            if "unsafe_bounds" not in problems or not row["allowed"] or "protected" in problems:
                continue
            layer = comps[key[0]]["layers"][key[1]]
            change = _fit(layer,row["matrices"],result["safe_box"],row["minimum"])
            if change:
                changes.append(dict(comp=key[0],layer=key[1],**change))
        if changes:
            final,_ = _scan(candidate,*options)
            if final["ok"]:
                original = {c["id"]: c for c in doc["comps"]}
                for change in changes:
                    cid,idx = change["comp"],change["layer"]
                    edited = comps[cid]["layers"][idx]
                    original[cid]["layers"][idx].update(p=edited["p"],font_size=edited["font_size"])
                final["changes"]=changes
                return final
        return result
    except (Review, KeyError, IndexError, TypeError, ValueError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc,Review) else "文字或合成数据不完整，需人工复核"
        return dict(ok=False,issues=[dict(code="manual_review",comp="",layer=-1,frame=0,
                    reason=reason)],warnings=[],requires_review=True,changes=[],checked_layers=0,checked_frames=0)
