"""Reconcile the material allowlist with exact local originals, including every sequence member."""
from core import *
from timeline import media_paths
import zipfile
from contextlib import ExitStack

def source_check(root,j,doc,files):
    requested=doc.get('review',{}).get('sources')
    if requested is None:
        return {'state':'not_declared','rule':'R11','reason':'未声明来源清单，仅核对工程依赖和已登记的素材'}
    require(isinstance(requested,dict),'来源须按素材目录代号声明')
    permitted={};catalogs={};seen={};summary={}
    assets={a['id']:a for a in doc['assets']}
    with ExitStack()as stack:
        for role,spec in requested.items():
            name(role)
            require(isinstance(spec,dict)and set(spec)<={'name','assets','zip_sha256','project_path'} and
                    isinstance(spec.get('assets'),dict) and spec['assets'],'须指定原件名称和资产帧数 '+role)
            db=read(contained(root,'analysis/assets-'+role+'.json'))
            src=Path(db['source'])
            require(src.is_absolute() and src.exists() and not link(src) and src.resolve()==src and src.name==spec['name'],'原件名称、路径不符或缺失 '+role)
            if 'project_path'in spec:
                require(src==contained(root,spec['project_path']),'原稿不在约定的项目目录 '+role)
            z=None
            if db['zip_sha256']:
                require(src.is_file() and sha(src)==db['zip_sha256']==spec.get('zip_sha256',db['zip_sha256']),'来源压缩包已变化 '+role)
                z=stack.enter_context(zipfile.ZipFile(src))
                names=[v.filename.casefold()for v in z.infolist() if not v.is_dir()]
                require(len(names)==len(set(names)),'来源压缩包含同名条目')
            else:
                require('zip_sha256' not in spec and src.suffix.lower()!='.zip','来源类型不符 '+role)
            catalogs[role]=(db,src,z)
            summary[role]=dict(original=src.name,zip_sha256=db['zip_sha256'],files=0,assets=[])
            for k,n in spec['assets'].items():
                require(k not in permitted and type(n)is int and n>=1 and k in assets,'清单重复、未使用或数量错误 '+k)
                permitted[k]=(role,n)
        for a in doc['assets']:
            key=a['id'];rels=media_paths(a)
            if a['path'].lower().endswith('.wav') and j['source_audio']:
                require(len(rels)==1 and files[rels[0]]==j['mix_sha256'],'工程声音不是原片的对齐音轨')
                seen[rels[0]]=j['mix_sha256'];continue
            require(key in permitted,'存在来源清单之外的素材 '+key)
            role,count=permitted.pop(key)
            db,src,z=catalogs[role]
            record=read(contained(root,'specs/source-'+name(key)+'.json'))
            require(record['catalog']==role and record['asset']['id']==key and record['asset']['path']==a['path'],'素材身份或来源不符 '+key)
            index=record['index']
            require(type(index)is int and 0<=index<len(db['items']),'未登记的素材编号')
            item=db['items'][index];members=record['names']
            require(count==len(rels)==len(members)==len(record['sha256']),'序列长度不符合约定 '+key)
            require(members==item['members'] or (count==1 and members[0] in item['members']),'原件成员有遗漏或顺序变化 '+key)
            for path,rel,h in zip(rels,members,record['sha256']):
                safe_parts(rel)
                require(path not in seen,'重复引用路径导致数量不确定 '+path)
                if z:
                    info=z.getinfo(rel)
                    require(0<info.file_size<512*1024**2 and info.external_attr>>28!=10 and not info.flag_bits&1,'素材成员异常')
                    with z.open(info)as fd:digest=hashlib.file_digest(fd,'sha256').hexdigest()
                else:
                    require(src.is_dir()or src.name==rel,'文件与原稿不一致')
                    digest=sha(contained(src,rel)if src.is_dir()else src)
                require(digest==h==files[path],'工程、登记和来源字节不符 '+path)
                seen[path]=digest
            summary[role]['files']+=count
            summary[role]['assets'].append(key)
        require(not permitted and seen==files,'来源表、工程清单和媒体文件集合不一致')
    return dict(rule='R11',state='pass',files=len(seen),catalogs=summary,aligned_audio=bool(j['source_audio']),
                verified_hashes=fingerprint(seen))

