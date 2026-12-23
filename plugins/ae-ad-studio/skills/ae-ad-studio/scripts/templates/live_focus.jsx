    // A separate composition is never referenced by the master. Preserve source row numbers.
    function windowRange(c,lo,hi){
        c.workAreaStart=0;c.workAreaDuration=hi/fps;
        c.workAreaStart=lo/fps;c.workAreaDuration=(hi-lo)/fps;
        c.time=lo/fps;
    }
    function buildFocus(){
        var v=d.rig.focus;if(!v)return;
        var tbl=liveMap(),c=app.project.items.addComp(v.name,v.w,v.h,1,v.n/fps,fps),i,j,r,s,l,original,ref={},a,k,p,items=[];
        state="preview";c.comment=v.id;c.bgColor=[.075,.10,.145];
        for(i=0;i<d.comps.length;i++)ref["_"+d.comps[i].id]=d.comps[i];
        for(i=1;i<=app.project.numItems;i++){
            a=app.project.item(i);
            if(a instanceof FolderItem && a.name===d.folders.x){c.parentFolder=a;break;}
        }
        for(i=0;i<v.items.length;i++){
            state="preview_"+i;r=v.items[i];s=ref["_"+r.cid].layers[r.i];
            original=tbl["AS.C."+r.cid].layer(r.source_index);
            if(r.kind==="null"){
                l=c.layers.addNull(c.duration);
                l.source.parentFolder=c.parentFolder;
            }else if(r.kind==="shape"){
                l=shapeLayer(c,s);
            }else{
                l=c.layers.add(original.source);if(l.hasAudio)l.audioEnabled=false;
                l.blendingMode=original.blendingMode;
            }
            l.name=r.name;l.label=original.label;l.comment="AS.P."+i;
            l.startTime=r.start/fps;
            if(r.expr.tm)l.timeRemapEnabled=true;
            l.inPoint=r.lo/fps;l.outPoint=r.hi/fps;
            a=transform(original,"anchor").valueAtTime(r.lo/fps,true);
            transform(l,"anchor").setValue([a[0],a[1]]);
            for(k in attr)if(attr.hasOwnProperty(k) && !r.expr[k] && !(r.gate && k==="o")){
                a=transform(original,attr[k]).valueAtTime(r.lo/fps,true);
                transform(l,attr[k]).setValue(k==="s"||k==="p"?[a[0],a[1]]:a);
            }
            items.push(l);
        }
        for(i=0;i<v.items.length;i++){
            state="previewLink_"+i;r=v.items[i];l=items[i];
            if(r.parent>=0)l.setParentWithJump(items[r.parent]);
            for(k in r.expr)if(r.expr.hasOwnProperty(k)){
                p=liveField(l,k);p.expression=r.expr[k];
                ensure(p.expressionEnabled && !p.expressionError,"preview "+k+" "+p.expressionError);
            }
        }
        for(i=0;i<v.marks.length;i++)c.markerProperty.setValueAtTime(v.marks[i][0]/fps,new MarkerValue(v.marks[i][1]));
        windowRange(c,v.start,v.end);
    }
    function checkFocus(tbl){
        var v=d.rig.focus;if(!v)return;
        var c=tbl[v.id],i,r,l,p,k,src,times,j,t,samples=0,expressions=0;
        state="previewOpen";
        ensure(c && c.name===v.name && c.numLayers===v.items.length,"preview count");
        ensure(Math.abs(c.workAreaStart*fps-v.start)<.01 && Math.abs(c.workAreaDuration*fps-v.end+v.start)<.01,"preview span");
        for(i=0;i<v.items.length;i++){
            r=v.items[i];l=c.layer(c.numLayers-i);src=tbl["AS.C."+r.cid].layer(r.source_index);
            state="previewCheck_"+i;
            ensure(l.name===r.name&&l.comment==="AS.P."+i,"preview slot");
            if(r.kind==="src")ensure(l.source.comment===src.source.comment,"preview source");
            ensure(r.parent<0?!l.parent:(l.parent&&l.parent.index===c.numLayers-r.parent),"preview relation");
            ensure(Math.abs(l.inPoint*fps-r.lo)<.01&&Math.abs(l.outPoint*fps-r.hi)<.01,"preview trim");
            for(k in r.expr)if(r.expr.hasOwnProperty(k)){
                p=liveField(l,k);state="preview_"+i+"_"+k;
                ensure(p.expressionEnabled && liveText(p.expression)===liveText(r.expr[k]),"preview expression");
                times=[r.lo,Math.max(r.lo,Math.min(r.hi-1,v.start)),r.hi-1];
                for(j=0;j<times.length;j++){
                    t=times[j]/fps;
                    var value=p.valueAtTime(t,false),real=liveField(src,k).valueAtTime(t,false);
                    ensure(liveEqual(value,real)&&!p.expressionError,"preview sample "+times[j]+" "+p.expressionError);
                    samples++;
                }
                expressions++;
            }
        }
        app.project.items.addFolder("ASFOCUS_"+c.numLayers+"_"+expressions+"_"+samples+"_END");
    }
