(function(d){
    // A fresh -m instance only. All projects opened here are staged copies.
    if(!app.project || app.project.file || app.project.numItems || app.project.dirty)return;
    var src=new File(d.src),dst=new File(d.dst),proof=new File(d.proof),phase="open";
    if(!src.exists || dst.exists || proof.exists)return;
    app.exitAfterLaunchAndEval=true;
    app.beginSuppressDialogs();
    var rows=[],links={},assets={},relinked=0;
    function check(ok,why){if(!ok)throw Error(why);}
    function path(f){return f.fsName.replace(/\\/g,"/").toLowerCase();}
    function row(){
        var fields=[];
        for(var j=0;j<arguments.length;j++)fields.push(encodeURIComponent(String(arguments[j])));
        rows.push(fields.join("|"));
    }
    // Project comments provide an ASCII receipt even when script file I/O is disabled.
    // Only the disposable receipt contains these folders, never the working project.
    function receipt(){
        var data=rows.join(":"),size=4000,n=Math.ceil(data.length/size),p=app.project;
        for(var i=0;i<n;i++){
            var part=data.substr(i*size,size);
            p.items.addFolder("receipt"+i).comment=d.token+"_"+i+"_"+n+"_"+part+"@"+d.token;
        }
        p.save(proof);
    }
    function locate(file){
        var full=path(file),local=links["$"+full];
        if(local)return local;
        var parts=full.split("/"),j;
        // Match the package-relative path. A missing subfolder must never
        // silently select an unrelated root file with the same basename.
        for(j=0;j<parts.length-1;j++){
            if(parts[j]===d.mediaName.toLowerCase() || parts[j]==="media")
                return assets["$"+parts.slice(j+1).join("/")]||null;
        }
        for(j=0;j<parts.length-1;j++){
            var match=assets["$"+parts.slice(j).join("/")];
            if(match)return match;
        }
        return null;
    }
    function localize(v,opening){
        if(v.proxySource && v.proxySource instanceof FileSource)check(v.proxySource.file,"missing_proxy");
        if(v.proxySource && v.proxySource.file){
            var proxy=links["$"+path(v.proxySource.file)];
            check(proxy && v.proxySource.file.exists,"external_proxy");
            if(!opening)row("P",v.id,proxy.rel,v.proxySource.isStill?1:0);
        }
        if(!(v instanceof FootageItem))return;
        var f=v.file;
        if(!f && v.footageMissing && v.mainSource.missingFootagePath)f=new File(v.mainSource.missingFootagePath);
        if(!f){check(!v.footageMissing,"missing_footage");return;}
        var entry=locate(f);
        check(entry && entry.file.exists,"unmapped_footage");
        if(opening && (v.footageMissing || path(f)!==path(entry.file))){
            // A generic replace cannot preserve layered imports or sequence interpretation.
            check(!/\.(psd|psb|ai|eps|pdf|c4d)$/i.test(entry.rel),"layered_relink");
            check(v.mainSource.isStill || /\.(mov|mp4|m4v|avi|mxf|webm|wav|mp3|aac|aif|aiff|m4a|flac|ogg)$/i.test(entry.rel),"sequence_relink");
            var name=v.name,w=v.width,h=v.height,duration=v.duration,rate=v.frameRate;
            v.replace(entry.file); if(v.name!==name)v.name=name;
            check(v.width===w && v.height===h && (v.mainSource.isStill ||
                (Math.abs(v.duration-duration)<0.001 && Math.abs(v.frameRate-rate)<0.001)),"interpretation_changed");
            relinked++;
        }
        check(!v.footageMissing && v.file && path(v.file)===path(entry.file),"outside_media");
        if(!opening){
            var sequence=!v.mainSource.isStill && /\.(png|jpe?g|bmp|tiff?|tga|exr|dpx)$/i.test(entry.rel);
            row("F",v.id,v.name,entry.rel,v.width,v.height,v.duration,v.frameRate,
                v.mainSource.isStill?1:0,sequence?(v.mainSource.loop||0):1);
        }
    }
    function findComp(p,name){
        var found=null;
        for(var i=1;i<=p.numItems;i++){
            var v=p.item(i);
            if(v instanceof CompItem && v.name===name){check(!found,"duplicate_comp");found=v;}
        }
        check(found,"unknown_comp");return found;
    }
    function sourceText(layer){
        var group=layer.property("ADBE Text Properties");
        return group && group.property("ADBE Text Document");
    }
    function checkBranch(p,target,edited){
        var parents={},seen={},i,j,c,l,key,source;
        check(!target.useProxy,"target_proxy");
        for(i=1;i<=p.numItems;i++){
            c=p.item(i); if(!(c instanceof CompItem))continue;
            for(j=1;j<=c.numLayers;j++){
                l=c.layer(j);
                if(target.id!==edited.id)details(c,l,true);
                source=l.source;
                if(source && source instanceof CompItem){
                    key="$"+source.id;
                    if(!parents[key])parents[key]=[];
                    parents[key].push({parent:c,visible:l.enabled && !l.guideLayer});
                }
            }
        }
        check(!parents["$"+target.id],"target_shared");
        c=edited;
        while(c.id!==target.id){
            key="$"+c.id;
            check(!seen[key] && parents[key] && parents[key].length===1,"shared_or_unreachable");
            check(!c.useProxy && parents[key][0].visible,"hidden_branch");
            seen[key]=true;c=parents[key][0].parent;
        }
    }
    function edit(p,verify){
        if(!d.edit)return;
        var e=d.edit,c=findComp(p,e.comp);
        if(!verify)checkBranch(p,findComp(p,d.comp),c);
        check(e.layer<=c.numLayers,"unknown_layer");
        var l=c.layer(e.layer),prop=sourceText(l);
        check(prop && l.enabled && !l.guideLayer && !l.locked && !prop.numKeys && !prop.expression,"not_static_text");
        var t=Math.max(0,Math.min(l.inPoint,c.duration-c.frameDuration)),td=prop.value;
        if(!verify){
            var before=l.sourceRectAtTime(t,false),old=td.text,oldSize=td.fontSize;
            check(old!==e.text,"same_text");
            check(!e.fit || (!td.boxText && before.width>0 && before.height>0),"not_point_text");
            if(e.fit && td.characterRange)check(td.characterRange(0,-1).fontSize!==undefined,"mixed_font_sizes");
            e.original=old;e.originalSize=oldSize;e.layerName=l.name;
            e.w=before.width;e.h=before.height;
            td.text=e.text;prop.setValue(td);
            if(l.name!==e.layerName)l.name=e.layerName;
            if(e.fit){
                for(var i=0;i<6;i++){
                    var bounds=l.sourceRectAtTime(t,false);
                    if(bounds.width<=e.w+0.1 && bounds.height<=e.h+0.1)break;
                    td=prop.value;
                    td.fontSize=Math.max(1,td.fontSize*Math.min(e.w/bounds.width,e.h/bounds.height)*0.99);
                    prop.setValue(td);
                }
            }
        }else{
            check(td.text===e.text && l.name===e.layerName,"text_readback");
            var r=l.sourceRectAtTime(t,false);
            check(!e.fit || (r.width>0 && r.height>0 && r.width<=e.w+0.1 && r.height<=e.h+0.1),"text_overflow");
            row("E",e.original,td.text,e.originalSize,td.fontSize,e.w,e.h,r.width,r.height);
        }
    }
    function walk(prop,summary){
        if(!prop)return;
        try{
            if(prop.propertyType===PropertyType.PROPERTY){
                summary.keys+=prop.numKeys||0;
                if(prop.canSetExpression && prop.expression){
                    summary.expr++;
                    if(prop.expressionEnabled)summary.active++;
                }
            }else{
                for(var i=1;i<=prop.numProperties;i++)walk(prop.property(i),summary);
            }
        }catch(err){summary.unreadable++;}
    }
    function details(c,l,guardOnly){
        var seen={},a={keys:0,expr:0,active:0,unreadable:0},i,prop;
        var names=["ADBE Transform Group","ADBE Text Properties","ADBE Root Vectors Group",
            "ADBE Time Remapping","ADBE Audio Group","ADBE Material Options Group",
            "ADBE Camera Options Group","ADBE Light Options Group","ADBE Layer Styles"];
        for(i=1;i<=l.numProperties;i++){prop=l.property(i);if(prop){seen[prop.matchName]=true;walk(prop,a);}}
        for(i=0;i<names.length;i++)if(!seen[names[i]])walk(l.property(names[i]),a);
        if(guardOnly){check(!a.expr && !a.unreadable,"uncertain_branch");return;}
        var txt=sourceText(l),markers=l.property("ADBE Marker"),source=l.source;
        row("L",c.id,l.index,l.name,l.matchName,source?source.id:0,l.inPoint,l.outPoint,
            l.locked?1:0,txt?1:0,txt && !txt.numKeys && !txt.expression && !l.locked && l.enabled && !l.guideLayer?1:0,
            txt?txt.valueAtTime(l.inPoint,true).text:"",a.keys,a.expr,a.active,markers?markers.numKeys:0,a.unreadable);
    }
    function inspect(p,opening){
        var comps=0,layers=0;
        for(var i=1;i<=p.numItems;i++){
            var v=p.item(i);
            if(v instanceof CompItem || v instanceof FootageItem)localize(v,opening);
            if(v instanceof CompItem){
                comps++;layers+=v.numLayers;
                if(!opening){
                    row("C",v.id,v.name,v.width,v.height,v.duration,v.frameRate,v.numLayers,v.markerProperty.numKeys);
                    for(var j=1;j<=v.numLayers;j++)details(v,v.layer(j));
                }
            }
        }
        return p.numItems+"-"+comps+"-"+layers;
    }
    try{
        for(var i=0;i<d.files.length;i++){
            var rel=d.files[i],a={rel:rel,file:new File(d.media+"/"+rel)};
            assets["$"+rel.toLowerCase()]=a;links["$"+path(a.file)]=a;
        }
        var p=app.open(src);
        check(p && path(p.file)===path(src),"copy_open");
        var target=findComp(p,d.comp);
        phase="relink";
        var shape=inspect(p,true);
        phase="edit";edit(p,false);
        phase="save";check(!dst.exists,"occupied");p.save(dst);
        p.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        phase="reopen";p=app.open(dst);check(p && path(p.file)===path(dst),"copy_reopen");
        target=findComp(p,d.comp);
        phase="readback";edit(p,true);
        phase="enumerate";check(inspect(p,false)===shape,"structure_changed");
        row("R",target.id,relinked,p.numItems);
        p.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        phase="report";receipt();
    }catch(err){
        try{
            app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
            rows=[];row("ERROR",phase,err.line,/^[a-z_]+$/.test(err.message)?err.message:"ae_error");
            if(!proof.exists)receipt();
        }catch(ignored){}
    }finally{
        try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(_){}
        app.endSuppressDialogs(false);
    }
})(/*INPUT*/);
