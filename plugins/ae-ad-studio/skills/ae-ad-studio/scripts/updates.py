"""Optional GitHub marketplace maintenance. No project inputs, telemetry or background process."""
from pathlib import Path
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import urllib.request

from core import VERSION, HOME, Problem, require, contained, absolute, check_tree, atomic, read, link

PLUGIN = 'ae-ad-studio'
MARKET = 'ae-ad-studio-community'
REPO = 'tanglifu30-blip/' + PLUGIN
URL = 'https://github.com/' + REPO + '.git'
API = 'https://api.github.com/repos/' + REPO + '/releases/latest'
CACHE = 'plugins/cache/' + MARKET + '/' + PLUGIN
SOURCE = '.tmp/marketplaces/' + MARKET


def semver(value):
    require(re.fullmatch(r'(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}', value), '非法版本')
    return tuple(map(int, value.split('.')))


def _store():
    base = absolute(os.environ.get('CODEX_HOME') or Path.home()/'.codex')
    require(base.resolve() == base and not link(base), '不支持重定向配置目录')
    return base


def _source(base):
    cfg = tomllib.loads(contained(base, 'config.toml').read_text('utf-8-sig'))
    owner = cfg.get('marketplaces', {}).get(MARKET)
    active = cfg.get('plugins', {}).get(PLUGIN+'@'+MARKET, {})
    # Only a known, unpinned installation is eligible. Never change local or tagged sources.
    return owner == dict(source=URL, source_type='git') and active.get('enabled') is True


def _summary(folder):
    result = {}
    for p in check_tree(folder):
        require(p.stat().st_size <= 4*1024*1024, '异常安装内容')
        b = p.read_bytes()
        if p.suffix != '.png':
            b = b.replace(b'\r\n', b'\n')
        result[p.relative_to(folder).as_posix()] = hashlib.sha256(b).hexdigest()
    require('plugin.json' in result and '.codex-plugin/plugin.json' in result, '插件不完整')
    return result


def _call(directory, *args):
    allowed = {'APPDATA','LOCALAPPDATA','USERPROFILE','PATH','PATHEXT','PROGRAMFILES',
               'PROGRAMDATA','COMSPEC','TEMP','TMP','WINDIR','SYSTEMROOT','SYSTEMDRIVE'}
    env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
    # Some Windows installations access public GitHub through a local forwarder.
    # Never forward credentials, arbitrary proxy URLs, git overrides or other ambient settings.
    for key in ('HTTPS_PROXY','HTTP_PROXY'):
        value = os.environ.get(key, '')
        match = re.fullmatch(r'http://127[.]0[.]0[.]1:([1-9][0-9]{0,4})/?', value)
        if match and int(match[1]) <= 65535:
            env[key] = value
    env.update(CODEX_HOME=str(directory), CODEX_DISABLE_UPDATE_CHECK='1',
               GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='credential.helper', GIT_CONFIG_VALUE_0='')
    p = subprocess.run(args, env=env, cwd=directory, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=90, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    require(p.returncode == 0, '更新工具失败')
    return p.stdout


def _codex(base, *args):
    packages = Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex/node_modules/@openai'
    cli = next(packages.glob('codex-win32-*/vendor/*/bin/codex.exe'), None) or shutil.which('codex.exe')
    require(cli, '找不到 Codex CLI')
    result = json.loads(_call(base, cli, 'plugin', *args, '--json'))
    require(not result.get('errors'), '插件市场返回错误')


class _FixedEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Problem('不跟随更新地址重定向')


def _latest():
    request = urllib.request.Request(API, headers={'User-Agent':'AE-Ad-Studio-Updater'})
    with urllib.request.build_opener(_FixedEndpoint()).open(request,timeout=8) as r:
        require(r.status == 200 and r.geturl() == API, '更新来源无效')
        data = json.loads(r.read(512*1024))
    tag = data['tag_name']
    require(tag.startswith('v') and data['draft'] is False and data['prerelease'] is False, '非稳定版本')
    ver = tag[1:]
    semver(ver)
    files = {a['name'] for a in data['assets'] if a['state']=='uploaded' and a['size']>0}
    require({f'{PLUGIN}-{ver}.zip',f'{PLUGIN}-{ver}.sha256'} <= files,'发行附件尚未齐备')
    return ver


def _head(base):
    repo = contained(base, SOURCE)
    require(_call(base,'git','-C',repo,'remote','get-url','origin').decode().strip() == URL, '非官方来源')
    return _call(base,'git','-C',repo,'rev-parse','HEAD').decode().strip()


def _stage(temp, version):
    stage = temp/'stage'
    stage.mkdir()
    _codex(stage,'marketplace','add',REPO,'--ref','v'+version)
    _codex(stage,'add',PLUGIN+'@'+MARKET)
    tip = _head(stage)
    heads = _call(stage,'git','ls-remote',URL,'refs/heads/main','refs/tags/v'+version).decode().splitlines()
    refs = {row.split()[1]:row.split()[0] for row in heads}
    require(refs.get('refs/tags/v'+version)==tip, '发行标签已改变')
    install = contained(stage,CACHE+'/'+version)
    require(read(install/'plugin.json')['version'] == version, '安装版本不一致')
    expected = _summary(install)
    require(expected == _summary(contained(stage,SOURCE+'/plugins/'+PLUGIN)),'暂存文件不一致')
    main = refs['refs/heads/main']
    if main != tip:
        # Documentation-only changes are fine, but never take unreleased executable code.
        preview = temp/'preview'
        preview.mkdir()
        _codex(preview,'marketplace','add',REPO)
        require(_head(preview)==main and _summary(contained(preview,SOURCE+'/plugins/'+PLUGIN))==expected,
                '主分支插件尚未发布')
        catalog = SOURCE+'/.agents/plugins/marketplace.json'
        require(read(contained(stage,catalog))==read(contained(preview,catalog)), '市场清单未发布')
    return main, expected


@contextmanager
def _lock(base):
    p = contained(base, '.ae-ad-studio-update.lock')
    with p.open('x') as f:
        f.write(str(os.getpid()))
    try:
        yield
    finally:
        p.unlink()


def _upgrade(base,old,version,temp):
    current = contained(base,CACHE+'/'+old)
    original = _summary(current)
    require(original == _summary(contained(base,SOURCE+'/plugins/'+PLUGIN)), '检测到本地改动或缓存落后')
    _head(base)
    tip,expected = _stage(temp,version)
    require(_source(base) and not contained(base,CACHE+'/'+version).exists(), '来源变化或目标已存在')
    # Only these two tool-managed locations are restored on error. Never replace config.toml.
    roots = (contained(base,SOURCE), contained(base,CACHE))
    backups = []
    for i,root in enumerate(roots):
        require(all(p.stat().st_nlink==1 for p in check_tree(root)),'不支持链接缓存')
        backups.append(Path(shutil.copytree(root,temp/('old'+str(i)))))
    try:
        _codex(base,'marketplace','upgrade',MARKET)
        target = contained(base,CACHE+'/'+version)
        require(_source(base) and _head(base)==tip and _summary(target)==expected, '升级后校验失败')
        require(_summary(contained(base,SOURCE+'/plugins/'+PLUGIN))==expected, '市场文件变化')
    except Exception:
        for i,(root,backup) in enumerate(zip(roots,backups)):
            require(root.resolve()==root and not link(root), '缓存路径改变')
            if root.exists():
                root.rename(temp/('failed'+str(i)))
            backup.rename(root)
        require(_summary(current)==original,'旧版本需恢复')
        return dict(state='rolled_back',version=old)
    return dict(state='updated',version=version,reload=True)


def check(base):
    old = VERSION
    install = contained(base,CACHE+'/'+old)
    if HOME.parents[2] != install or not _source(base):
        return dict(state='unsupported_source',version=old)
    with _lock(base):
        version = _latest()
        if semver(version) <= semver(old):
            return dict(state='current',version=old)
        # Failed rollback leaves the backup on disk. Only clean up known, completed runs.
        temp = Path(tempfile.mkdtemp(dir=base,prefix='.ae-update-'))
        try:
            outcome = _upgrade(base,old,version,temp)
        except Exception:
            if any(temp.glob('old*')):
                return dict(state='recovery_required',backup=str(temp),version=old)
            raise
        finally:
            if not any(temp.glob('old*')) and temp.exists() and temp.resolve()==temp:
                shutil.rmtree(temp,ignore_errors=True)
        if temp.exists() and temp.resolve()==temp:
            shutil.rmtree(temp,ignore_errors=True)
        return outcome


def manage(action, agree=False):
    try:
        base = _store()
        path = contained(base, 'ae-ad-studio-updates.json')
        if action in ('enable','disable'):
            require(action == 'disable' or agree, '开启前需要用户明确同意')
            if action=='enable':
                require(HOME.parents[2] == contained(base,CACHE+'/'+VERSION) and _source(base),
                        '仅支持从官方 GitHub 默认分支安装的版本')
            atomic(path,dict(source=URL,enabled=action=='enable'))
        enabled = path.is_file() and read(path)==dict(source=URL,enabled=True)
        if action=='check' and enabled:
            try:
                return dict(enabled=True,**check(base))
            except Exception:
                return dict(enabled=True,state='deferred',version=VERSION)
        return dict(enabled=enabled,state='enabled' if enabled else 'disabled',version=VERSION)
    except (OSError,ValueError,KeyError,TypeError):
        if action in ('enable','disable'):
            raise
        return dict(enabled=False,state='unavailable',version=VERSION)
