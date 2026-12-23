    // Closed compiler output only. No plan text is ever evaluated as script.
    var liveRows={},liveBank={},liveFx={"slider":"ADBE Slider Control","check":"ADBE Checkbox Control",
                       "point":"ADBE Point Control","layer":"ADBE Layer Control"};
    function liveId(cid,i){return "K"+cid+"#"+i;}
    function liveOp(cid,i){return liveRows[liveId(cid,i)];}
    function liveField(l,key){
        if(key==="tm")return l.property("ADBE Time Remapping");
        if(key==="gate")return l.property("ADBE Effect Parade").property("路线变更（自动）").property(1);
        return transform(l,attr[key]);
    }
    function liveSlot(tbl,r){
        var c=tbl["AS.C."+r.cid];
        ensure(c && c.numLayers===r.n,"comp or count");
        var l=c.layer(r.n-r.i);
        ensure(l.name===r.name && l.comment.split("  /  ")[0]==="AS.L."+r.i,"layer identity");
        return l;
    }
    function liveArray(v){return v instanceof Array && v.length && v[0] instanceof Array;}
    function liveVal(v){return v.length===2?v[1]:v.slice(1);}
    function liveEqual(a,b){
        if(b instanceof Array){
            if(!(a instanceof Array)||a.length!==b.length)return false;
            for(var x=0;x<b.length;x++)if(!liveEqual(a[x],b[x]))return false;
            return true;
        }
        return isFinite(a)&&Math.abs(a-b)<.003;
    }
    function liveCtrl(l,s){
        var list=l.property("ADBE Effect Parade");
        ensure(!list.property(s.name),"duplicate control "+s.name);
        var ctrl=list.addProperty(liveFx[s.kind]);ctrl.name=s.name;
        var p=ctrl.property(1),v=s.values,tm=[],vals=[],i,mode;
        if(liveArray(v)){
            for(i=0;i<v.length;i++){tm.push(v[i][0]/fps);vals.push(liveVal(v[i]));}
            p.setValuesAtTimes(tm,vals);
            mode=s.hold?KeyframeInterpolationType.HOLD:KeyframeInterpolationType.LINEAR;
            for(i=1;i<=p.numKeys;i++){
                p.setInterpolationTypeAtKey(i,mode,mode);
                if(s.kind==="point" && p.isSpatial){p.setSpatialAutoBezierAtKey(i,false);p.setSpatialContinuousAtKey(i,false);var zero=p.keyInSpatialTangent(i).length===3?[0,0,0]:[0,0];p.setSpatialTangentsAtKey(i,zero,zero);}
            }
        }else p.setValue(v);
    }
    function liveCheckCtrl(l,s){
        var e=l.property("ADBE Effect Parade").property(s.name);
        ensure(e&&e.matchName===liveFx[s.kind],"control type "+s.name);
        var p=e.property(1),v=s.values,i;
        var gate=s.name==="路线变更（自动）";
        ensure(p.expressionEnabled===gate,"unexpected control expression");
        if(liveArray(v)){
            ensure(p.numKeys===v.length,"control keys "+s.name);
            for(i=1;i<=v.length;i++){
                ensure(Math.abs(p.keyTime(i)*fps-v[i-1][0])<.01 && liveEqual(p.keyValue(i),liveVal(v[i-1])),"control key "+s.name+" "+i);
                if(s.hold && i<v.length)ensure(p.keyOutInterpolationType(i)===KeyframeInterpolationType.HOLD,"state interpolation");
            }
        }else ensure(p.numKeys===0&&liveEqual(gate?p.valueAtTime(0,true):p.value,v),"control default "+s.name);
    }
    function liveMap(){
        var tbl={},i,x;
        for(i=1;i<=app.project.numItems;i++){
            x=app.project.item(i);
            if(x instanceof CompItem || x instanceof FootageItem)tbl[x.comment]=x;
        }
        return tbl;
    }
    /*FOCUS*/
    function liveBuild(){
        if(!d.rig)return;
        var tbl=liveMap(),i,j,k,b,r,c,q,l,src,clip,plan=d.rig,e;
        for(i=0;i<plan.banks.length;i++){
            b=plan.banks[i];state="bank_"+i;
            ensure(!tbl[b.id],"existing bank");
            c=app.project.items.addComp("联动 ｜ 发射弹型 "+(i+1),b.w,b.h,1,b.n/fps,fps);
            c.comment=b.id;liveBank[b.id]=c;
            for(j=0;j<b.clips.length;j++){
                clip=b.clips[j];src=tbl["AS.C."+clip.src];
                ensure(src && src.width===b.w && src.height===b.h,"bank source");
                if(!j)c.parentFolder=src.parentFolder;
                l=c.layers.add(src);l.startTime=clip.at/fps;l.inPoint=clip.at/fps;l.outPoint=(clip.at+clip.n)/fps;
            }
        }
        for(i=0;i<plan.items.length;i++){
            r=plan.items[i];state="liveInit_"+r.cid+"_"+r.i;
            l=liveSlot(tbl,r);
            ensure(!l.locked && Math.abs(l.inPoint*fps-r.orig[0])<.02 && Math.abs(l.outPoint*fps-r.orig[1])<.02,"wrong trim");
            for(j=0;j<r.controls.length;j++)liveCtrl(l,r.controls[j]);
            if(r.bank){
                var oldName=l.name;
                l.replaceSource(liveBank[r.bank],false);l.name=oldName;
            }
            if(r.expr.tm){
                ensure(l.canSetTimeRemapEnabled && !l.timeRemapEnabled,"unexpected remap");
                l.timeRemapEnabled=true;
            }
            if(r.trim||r.bank||r.expr.tm){
                var trim=r.trim||r.orig;
                l.inPoint=trim[0]/fps;l.outPoint=trim[1]/fps;
            }
        }
        for(i=0;i<plan.items.length;i++){
            r=plan.items[i];l=liveSlot(tbl,r);
            for(k in r.expr)if(r.expr.hasOwnProperty(k)){
                state="liveApply_"+r.cid+"_"+r.i+"_"+k;
                q=liveField(l,k);
                ensure(q && q.canSetExpression && !q.expressionEnabled && !q.expression,"no overwrite");
                q.expression=r.expr[k];
                ensure(q.expressionEnabled && !q.expressionError,"expression "+q.expressionError);
            }
        }
        buildFocus();
    }
    function liveText(s){return String(s).replace(/\r\n?/g,"\n");}
    function liveCheck(tbl){
        if(!d.rig)return;
        var plan=d.rig,i,j,k,b,c,r,l,q,v,lo,hi,tm,stamp,ctrl=0,expr=0,samples=0;
        for(i=0;i<plan.banks.length;i++){
            b=plan.banks[i];state="liveAuditBank_"+i;c=tbl[b.id];
            ensure(c && c.numLayers===b.clips.length && c.width===b.w && c.height===b.h && Math.abs(c.duration*fps-b.n)<.01,"bank size");
            for(j=0;j<b.clips.length;j++){
                l=c.layer(c.numLayers-j);
                ensure(l.source.comment==="AS.C."+b.clips[j].src && Math.abs(l.inPoint*fps-b.clips[j].at)<.01 &&
                    Math.abs(l.outPoint*fps-b.clips[j].at-b.clips[j].n)<.01,"bank key");
            }
        }
        for(i=0;i<plan.items.length;i++){
            r=plan.items[i];liveRows[liveId(r.cid,r.i)]=r;state="liveAudit_"+r.cid+"_"+r.i;
            l=liveSlot(tbl,r);
            if(r.bank)ensure(l.source.comment===r.bank,"weapon bank");
            lo=(r.trim||r.orig)[0];hi=(r.trim||r.orig)[1];
            ensure(Math.abs(l.inPoint*fps-lo)<.01 && Math.abs(l.outPoint*fps-hi)<.01,"trim audit");
            for(j=0;j<r.controls.length;j++){liveCheckCtrl(l,r.controls[j]);ctrl++;}
            for(k in r.expr)if(r.expr.hasOwnProperty(k)){
                state="liveAudit_"+r.cid+"_"+r.i+"_"+k;
                q=liveField(l,k);
                ensure(q && q.expressionEnabled && liveText(q.expression)===liveText(r.expr[k]),"expression source");
                tm=[r.orig[0],Math.floor((r.orig[0]+r.orig[1]-1)/2),r.orig[1]-1];
                if(k==="p")tm.push(r.orig[1]);
                for(j=0;j<tm.length;j++){
                    v=q.valueAtTime(tm[j]/fps,false);
                    ensure(q.expressionEnabled && !q.expressionError && liveEqual(v,v),"expression F"+tm[j]+" "+q.expressionError);
                    samples++;
                }
                expr++;
            }
        }
        checkFocus(tbl);
        ensure(expr===plan.summary.expressions && ctrl===plan.summary.controls,"binding mismatch");
        app.project.items.addFolder("ASLIVE_"+plan.items.length+"_"+expr+"_"+ctrl+"_"+samples+"_END");
    }
