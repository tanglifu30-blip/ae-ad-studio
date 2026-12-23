"""Plan R02 hide-layer comparisons. Only the rendered pixels can pass them."""
from copy import deepcopy
import math
import unicodedata
from core import Problem, require


def _scene(plan, j):
    master = plan.get('master', 'master')
    comps = list(plan.get('comps', []))
    if 'layers' in plan or 'hud' in plan:
        camera = {'src': 'world', **plan.get('camera', {})}
        comps += [dict(id='world', layers=plan.get('layers', [])),
                  dict(id=master, layers=[camera, *plan.get('hud', [])])]
    project = j or plan
    scenes = {}
    for c in comps:
        require(c['id'] not in scenes, '自动检查遇到重名合成')
        scenes[c['id']] = dict(w=project.get('width'), h=project.get('height'),
                               n=project.get('frames')) | c
    require(master in scenes, '自动检查缺少主合成')
    for scene in scenes.values():
        for k in ('w', 'h', 'n'):
            if scene[k] is None:
                scene[k] = scenes[master][k]
            require(type(scene[k]) is int and scene[k] > 0, '自动检查需要画幅尺寸与总帧数')
    return master, scenes


def _find(c, key):
    if type(key) is int:
        require(0 <= key < len(c['layers']), '自动检查图层序号越界')
        return c['layers'][key]
    require(isinstance(key, str) and key, '自动检查需提供图层 ID 或名称')
    for field in ('id', 'name'):
        found = [l for l in c['layers'] if l.get(field) == key]
        if found:
            require(len(found) == 1, '自动检查图层不唯一 ' + key)
            return found[0]
    raise Problem('自动检查找不到图层 ' + key)


def _active(l):
    opacity = l.get('o', 100)
    if isinstance(opacity, list):
        opacity = max(k[1] for k in opacity)
    return l.get('visible', True) and opacity > 0


def _at(l, k, f, default):
    v = l.get(k, default)
    if not isinstance(v, list) or not v or not isinstance(v[0], list):
        return v
    curve = l.get('curve', 'linear')
    mode = curve if isinstance(curve, str) else curve.get(k, 'linear')
    if f <= v[0][0]:
        values = v[0][1:]
    elif f >= v[-1][0]:
        values = v[-1][1:]
    else:
        for a, b in zip(v, v[1:]):
            if a[0] <= f < b[0]:
                if mode == 'smooth' and f != a[0]:
                    return None
                u = 0 if mode == 'hold' else (f-a[0]) / (b[0]-a[0])
                values = [x+(y-x)*u for x, y in zip(a[1:], b[1:])]
                break
    return values[0] if len(values) == 1 else values


def _pose(l, c, f, removed=False):
    if not (l.get('f', 0) <= f < l.get('t', c['n'])):
        return None
    if not removed and not _active(l):
        return None
    o = _at(l, 'o', f, 100)
    # For a disabled plate, sample its original opacity track when available.
    if o is None or (o < (85 if removed else 97) and not (removed and l.get('o') == 0)):
        return None
    p = _at(l, 'p', f, [c['w']/2, c['h']/2])
    s = _at(l, 's', f, 100)
    if s is None or p is None or _at(l, 'r', f, 0) != 0:
        return None
    sx, sy = s if isinstance(s, (list, tuple)) else (s, s)
    if min(sx, sy) <= 0:
        return None
    return p[0], p[1], sx/100, sy/100


def _geometry(l, plate=False):
    """Anchor-relative bounds. A broad safety margin separates glyphs from plate probes."""
    if not plate and 'text' in l:
        text = l['text']
        require('a' not in l and text.strip() and len(text.splitlines()) == 1
                and any(ch.isalnum() for ch in text), '文字需单行、默认锚点且有可识别字符')
        size = l.get('font_size', 40)
        tracking = l.get('tracking', 0)
        require(size > 0 and 0 <= tracking <= 300, '文字字号或字距无法自动测量')
        em = sum(1 if unicodedata.east_asian_width(ch) in 'WFA' else .75 for ch in text)
        w = size * (em + (len(text)-1)*tracking/1000)
        x = {'left': w/2, 'right': -w/2, 'center': 0}[l.get('align', 'center')]
        pad = 4 + (l.get('stroke_width', 1) if l.get('stroke') else 0)
        return x, 0, w, size, pad
    shapes = l.get('shapes', [])
    if isinstance(shapes, dict):
        shapes = [shapes]
    require(len(shapes) == 1 and shapes[0].get('type') == 'rect' and shapes[0].get('fill')
            and shapes[0].get('opacity', 100) >= 70, '自动取样只支持单个实心矩形或单行文字')
    shape = shapes[0]
    w, h = shape['size']
    ax, ay = l.get('a', [0, 0])
    x, y = shape.get('xy', [0, 0])
    return x-ax, y-ay, w, h, 3 + max(0, shape.get('radius', 0))


def _rect(x1, y1, x2, y2):
    a, b = math.ceil(x1), math.ceil(y1)
    return [a, b, math.floor(x2)-a, math.floor(y2)-b]


def _overlap(a, b):
    x, y, w, h = a
    l, t, r, d = b
    return x < l+r and l < x+w and y < t+d and t < y+h


def _regions(boxes, count, main):
    inside, guards, plates = [], [], []
    for i, (x, y, w, h, pad) in enumerate(boxes):
        if min(w, h) < 14 or not (w/2 <= x <= main['w']-w/2 and h/2 <= y <= main['h']-h/2):
            return None
        if i < count:
            inside.append(_rect(x-.36*w, y-.33*h, x+.36*w, y+.33*h))
            guards.append([x-.55*w-pad, y-.55*h-pad, 1.1*w+2*pad, 1.1*h+2*pad])
        else:
            plates.append([x-w/2+pad, y-h/2+pad, w-2*pad, h-2*pad])
    if any(_overlap(a, b) for i, a in enumerate(guards) for b in guards[i+1:]):
        return None
    # Every retained object must lie on one plate, with room left for a
    # background probe. Sample the former plate area, never unrelated scenery.
    outside = []
    for x, y, w, h in inside:
        if sum(l <= x and t <= y and x+w <= l+r and y+h <= t+d for l,t,r,d in plates) != 1:
            return None
    for plate in plates:
        if not any(_overlap(plate, box) for box in inside):
            return None
        l, t, w, h = plate
        nearby = [g for g in guards if _overlap(plate, g)]
        if not nearby:
            return None
        strips = [_rect(l, t, min(g[0] for g in nearby), t+h),
                  _rect(max(g[0]+g[2] for g in nearby), t, l+w, t+h),
                  _rect(l, t, l+w, min(g[1] for g in nearby)),
                  _rect(l, max(g[1]+g[3] for g in nearby), l+w, t+h)]
        valid = [s for s in strips if min(s[2:]) >= 6]
        if not valid:
            return None
        outside.extend(sorted(valid, key=lambda s: s[2]*s[3], reverse=True)[:2])
    return inside, outside


def _visual(master, scenes, rule, items):
    c, main = scenes[rule['comp']], scenes[master]
    count = len(rule['keep'])
    placement = None
    if c is not main:
        links = [(s, l) for s in scenes.values() for l in s['layers'] if l.get('src') == c['id']]
        require(len(links) == 1 and links[0][0] is main, '自动取样需要唯一的直接预合成实例')
        placement = links[0][1]
    for l in items + ([placement] if placement else []):
        require('parent' not in l and not any(l.get(k) for k in
                ('mask', 'effects', 'adjust', 'motion', 'remap', 'track')),
                '存在绑定、效果、变速或遮罩，请提供实测 visual')
    shapes = [_geometry(l, i >= count) for i, l in enumerate(items)]

    def boxes(f):
        x, y, sx, sy = 0, 0, 1, 1
        if placement:
            pose = _pose(placement, main, f)
            if pose is None:
                return None
            x, y, sx, sy = pose
            ax, ay = placement.get('a', [c['w']/2, c['h']/2])
            x -= ax*sx
            y -= ay*sy
            f -= placement.get('start', placement.get('f', 0))
        result = []
        for i, (l, (cx, cy, w, h, pad)) in enumerate(zip(items, shapes)):
            pose = _pose(l, c, f, i >= count)
            if pose is None:
                return None
            u, v, a, b = pose
            u += cx*a
            v += cy*b
            if not (w*a/2 <= u <= c['w']-w*a/2 and h*b/2 <= v <= c['h']-h*b/2):
                return None
            result.append((x+u*sx, y+v*sy, w*a*sx, h*b*sy, pad*max(a*sx, b*sy, 1)))
        return result

    # vision checks every box on every selected frame. Keep a shared stable
    # interval and avoid estimating an ROI at an arbitrary transition midpoint.
    best = span = 0
    best_start = 0
    anchor = None
    for f in range(main['n']):
        row = boxes(f)
        if row is None or not _regions(row, count, main):
            span = 0
            continue
        if not span or any(abs(a-b) > 1 for p, q in zip(anchor, row) for a,b in zip(p,q)):
            span = 0
            anchor = row
        span += 1
        if span > best:
            best, best_start = span, f-span+1
    require(best >= 3, '名牌缺少连续三帧共同可读、稳定且留有底板保护区的画面，请补充实测 visual')
    frames = [best_start+round((best-1)*p) for p in (.2, .5, .8)]
    if len(set(frames)) != 3:
        frames = [best_start, best_start+best//2, best_start+best-1]
    inside, outside = _regions(boxes(frames[1]), count, main)
    visual = dict(frames=frames, inside=inside, outside=outside,
                  hide=rule['keep']+rule['remove'], min_inside=6, max_outside=5)
    if c is main:
        require(main['w'] <= 15000, '黑白底检查超出合成尺寸上限')
        visual.update(alpha=True, auto_opaque=True)
    return visual


def _infer(master, scenes):
    """Opt-in only. Require an unambiguous geometric match for every hidden plate."""
    requests = []
    for cid, c in scenes.items():
        plates = [l for l in c['layers'] if 'shapes' in l and not _active(l)]
        if not plates:
            continue
        texts = [l for l in c['layers'] if 'text' in l and _active(l)]
        require(len(plates)*len(texts) <= 128, '候选图层过多，请声明 keep 和 remove')
        rule = dict(type='badge', comp=cid, keep=[], remove=[], text={})
        for plate in plates:
            key = plate.get('id') or plate.get('name')
            require(key and _find(c, key) is plate, '请明确移除图层 ID')
            matches = []
            for text in texts:
                try:
                    _visual(master, scenes, dict(comp=cid, keep=[0], remove=[1]), [text, plate])
                except Problem:
                    continue
                matches.append(text)
            require(len(matches) == 1, '底板与文字无法一一匹配，请声明 keep 和 remove')
            text = matches[0]
            name = text.get('id') or text.get('name')
            require(name and _find(c, name) is text and name not in rule['keep'], '请明确保留文字 ID')
            rule['keep'].append(name)
            rule['remove'].append(key)
            rule['text'][name] = text['text']
        requests.append(rule)
    require(requests, '没有可自动配对的已移除底板')
    return requests


def _apply(doc, request, j):
    checks = deepcopy(doc.get('checks', []))
    if not request and not any(r.get('type') == 'badge' and r.get('remove') for r in checks):
        return 0
    master, scenes = _scene(doc, j)
    if request is True:
        requests = [] if any(r.get('type') == 'badge' for r in checks) else _infer(master, scenes)
    else:
        requests = request if isinstance(request, list) else [request] if request is not None else []
    for r in requests:
        require(isinstance(r, dict) and r.get('type', 'badge') == 'badge' and r.get('keep') and r.get('remove'),
                '请声明明确的 keep 和 remove')
        rule = {'type': 'badge', 'comp': master, **deepcopy(r)}
        if not any(all(old.get(k) == rule[k] for k in ('type','comp','remove','keep')) for old in checks):
            checks.append(rule)
    changed = 0
    for rule in checks:
        if rule.get('type') != 'badge' or not rule.get('remove'):
            continue
        require(rule.get('comp') in scenes, '名牌合成不存在')
        require(all(isinstance(rule.get(k), list) and rule[k] for k in ('keep','remove')),
                '名牌检查需要保留和移除图层列表')
        c = scenes[rule['comp']]
        keep = [_find(c, key) for key in rule['keep']]
        removed = [_find(c, key) for key in rule['remove']]
        require(len(set(map(id, keep+removed))) == len(keep+removed), '名牌图层重复或同时保留与移除')
        if any(_active(l) for l in removed) or not all(_active(l) for l in keep):
            continue  # Original structural rule must flag the unfinished edit.
        if rule.get('visual'):
            require(all(rule['visual'].get(k) for k in ('frames','hide','inside','outside')),
                    '显式名牌 visual 缺少实渲对照内容')
            continue
        rule['visual'] = _visual(master, scenes, rule, keep+removed)
        changed += 1
    if changed or len(checks) != len(doc.get('checks', [])):
        doc['checks'] = checks
    return changed


def apply_auto_visual(doc, request=None, j=None):
    """Fill missing badge witnesses in place. True opts into geometry inference.

    A keep/remove dict (or list) declares targets. A raw plan needs project j.
    The return count describes new sampling plans and is never a pixel verdict.
    """
    try:
        return _apply(doc, request, j)
    except Problem:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ArithmeticError) as error:
        raise Problem('自动检查无法确定图层几何或时间，请核对图层及手动取样区') from error
