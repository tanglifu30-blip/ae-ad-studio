// Native 2D film builder for After Effects 25.4. Source motion is expressed in frames.
(function(d){
    var dir=File($.fileName).parent.fsName+"/",base=d.base+"/",project=app.project;
    var fps=d.fps,mediaRoot=base+"Media/",dest=new File(base+"Master.aep"),proof=new File(dir+"proof.aep");
    var sampleText=null,sampleKey=null;
    var folders={},items={},checkedFonts={},state="start",shortId="",tryText=null,tryKey=null;
    var attr={p:"position",s:"scale",r:"rotation",o:"opacity"},count={layers:0,keys:0,text:0,shape:0,effects:0};
    function ensure(test, msg) { if (!test) throw new Error(msg); }
    function scalar(x, d) { return typeof x === "undefined" ? d : x; }
    function rgb(hex) {
        return [parseInt(hex.slice(1,3),16)/255,parseInt(hex.slice(3,5),16)/255,parseInt(hex.slice(5,7),16)/255];
    }
    function transform(l,k) {
        var names = {position:"ADBE Position",scale:"ADBE Scale",rotation:"ADBE Rotate Z",opacity:"ADBE Opacity",anchor:"ADBE Anchor Point"};
        return l.property("ADBE Transform Group").property(names[k]);
    }
    function sourceText(l) { return l.property("ADBE Text Properties").property("ADBE Text Document"); }
    function group(c,s,i) {
        var g = c.addProperty("ADBE Vector Group");
        g.name = s.name || ("Path " + (i+1));
        var list = g.property("ADBE Vectors Group"), a, shape, j, z, f, stroke;
        if (s.type === "rect") {
            a = list.addProperty("ADBE Vector Shape - Rect");
            a.property("ADBE Vector Rect Size").setValue(s.size);
            a.property("ADBE Vector Rect Roundness").setValue(s.radius || 0);
        } else if (s.type === "ellipse") {
            a = list.addProperty("ADBE Vector Shape - Ellipse");
            a.property("ADBE Vector Ellipse Size").setValue(s.size);
        } else {
            a = list.addProperty("ADBE Vector Shape - Group");
            shape = new Shape(); z = [];
            for (j=0; j<s.points.length; j++) z.push([0,0]);
            shape.vertices = s.points; shape.inTangents = s.ins || z; shape.outTangents = s.outs || z;
            shape.closed = scalar(s.closed,true);
            a.property("ADBE Vector Shape").setValue(shape);
        }
        if (s.stroke) {
            stroke = list.addProperty("ADBE Vector Graphic - Stroke");
            stroke.property("ADBE Vector Stroke Color").setValue(rgb(s.stroke));
            stroke.property("ADBE Vector Stroke Width").setValue(s.width || 1);
            stroke.property("ADBE Vector Stroke Line Cap").setValue(2);
            stroke.property("ADBE Vector Stroke Line Join").setValue(2);
        }
        if (s.fill) {
            f = list.addProperty("ADBE Vector Graphic - Fill");
            f.property("ADBE Vector Fill Color").setValue(rgb(s.fill));
        }
        var gt = g.property("ADBE Vector Transform Group");
        gt.property("ADBE Vector Position").setValue(s.xy || [0,0]);
        gt.property("ADBE Vector Group Opacity").setValue(scalar(s.opacity,100));
    }
    function shapeLayer(c,spec) {
        var l = c.layers.addShape();
        var list = l.property("ADBE Root Vectors Group");
        // The first vector group in an AE layer is drawn on top.
        for (var i=spec.shapes.length-1; i>=0; i--) group(list,spec.shapes[i],i);
        transform(l,"anchor").setValue([0,0]);
        return l;
    }
    function textStyle(prop,spec,value) {
        var doc = prop.value;
        doc.text = String(value).replace(/\r\n|\r|\n/g,"\r");
        doc.font = spec.font || "MicrosoftYaHei-Bold";
        doc.fontSize = spec.font_size || 64;
        doc.applyFill = true;
        doc.fillColor = rgb(spec.color || "#FFFFFF");
        doc.applyStroke = !!spec.stroke;
        if (spec.stroke) {
            doc.strokeColor = rgb(spec.stroke);
            doc.strokeWidth = spec.stroke_width || 1;
            doc.strokeOverFill = false;
        }
        doc.tracking = spec.tracking || 0;
        doc.justification = spec.align==="left" ? ParagraphJustification.LEFT_JUSTIFY :
            (spec.align==="right" ? ParagraphJustification.RIGHT_JUSTIFY : ParagraphJustification.CENTER_JUSTIFY);
        return doc;
    }
    function textLayer(c,spec) {
        var l = c.layers.addText(spec.text);
        var t = sourceText(l);
        t.setValue(textStyle(t,spec,spec.text));
        var r = l.sourceRectAtTime(0,false);
        var x = spec.align==="left" ? r.left : (spec.align==="right" ? r.left+r.width : r.left+r.width/2);
        transform(l,"anchor").setValue([x,r.top+r.height/2]);
        return l;
    }
    function interpolate(prop,k,curve) {
        var linear=KeyframeInterpolationType.LINEAR, smooth=KeyframeInterpolationType.BEZIER;
        var hold=KeyframeInterpolationType.HOLD, i, n, easeIn=[], easeOut=[];
        if (curve==="hold") { prop.setInterpolationTypeAtKey(k,hold,hold); return; }
        if (prop.isSpatial) {
            prop.setSpatialAutoBezierAtKey(k,false);
            prop.setSpatialContinuousAtKey(k,false);
            var tangent = prop.keyInSpatialTangent(k).length===3 ? [0,0,0] : [0,0];
            prop.setSpatialTangentsAtKey(k,tangent,tangent);
        }
        if (curve==="linear") { prop.setInterpolationTypeAtKey(k,linear,linear); return; }
        prop.setInterpolationTypeAtKey(k,smooth,smooth);
        n = prop.propertyValueType===PropertyValueType.TwoD ? 2 :
            (prop.propertyValueType===PropertyValueType.ThreeD ? 3 : 1);
        for (i=0; i<n; i++) { easeIn.push(new KeyframeEase(0,58)); easeOut.push(new KeyframeEase(0,36)); }
        prop.setTemporalEaseAtKey(k,easeIn,easeOut);
    }
    function keyable(v){return v instanceof Array && v.length>0 && v[0] instanceof Array;}
    function value(v){
        if(typeof v==="string" && v.substr(0,1)==="#"){var a=rgb(v);a.push(1);return a;}
        return v;
    }
    function setProp(q,v,curve,propName) {
        if (typeof v==="undefined" || v===null) return;
        if(!keyable(v)){ q.setValue(value(v));return; }
        var t=[],vals=[],i,r,n;
        for(i=0;i<v.length;i++) {
            r=v[i];t.push(r[0]/fps);
            vals.push(r.length===2 ? value(r[1]) : r.slice(1));
        }
        q.setValuesAtTimes(t,vals);
        if (q.numKeys!==t.length) throw new Error("key count "+propName+" "+q.numKeys+" vs "+t.length);
        if (curve!=="linear" || q.isSpatial){
            for(i=1;i<=q.numKeys;i++) interpolate(q,i,curve);
        } else if(curve==="linear" && propName!=="fx"){
            for(i=1;i<=q.numKeys;i++) q.setInterpolationTypeAtKey(i,KeyframeInterpolationType.LINEAR,KeyframeInterpolationType.LINEAR);
        }
    }
    function effects(l,s,c) {
        var i,j,rec,e,props,chain=l.property("ADBE Effect Parade");
        if (!s.effects) return;
        for(i=0;i<s.effects.length;i++){
            rec=s.effects[i];
            state=shortId+" FX "+rec[0];
            e=chain.addProperty(rec[0]);
            props=rec[1];
            for(j in props) if(props.hasOwnProperty(j)){
                state=shortId+" "+rec[0]+"-"+j;
                setProp(e.property(parseInt(j,10)),props[j],"linear","fx");
            }
        }
    }
    function mask(l,s) {
        var m=l.property("ADBE Mask Parade").addProperty("ADBE Mask Atom"),v=new Shape(),z=[];
        m.name=s.mask_label || (s.cutout ? "减去区域" : "取景 / 边界");
        if(s.cutout)m.maskMode=MaskMode.SUBTRACT;
        for(var i=0;i<s.mask.length;i++) z.push([0,0]);
        v.vertices=s.mask;v.inTangents=z;v.outTangents=z;v.closed=true;
        m.property("ADBE Mask Shape").setValue(v);
        if(s.feather)m.property("ADBE Mask Feather").setValue([s.feather,s.feather]);
    }
    function source(a){
        state="import "+a.id;
        var f=new File(mediaRoot+a.path);ensure(f.exists,"missing "+a.path);
        var io=new ImportOptions(f);io.sequence=a.n>0;
        if(a.n>0)io.forceAlphabetical=false;
        io.importAs=ImportAsType.FOOTAGE;
        var x=project.importFile(io);
        if(a.n>0){
            x.mainSource.conformFrameRate=fps;
            ensure(Math.abs(x.duration*fps-a.n)<.1,"source sequence "+x.duration*fps+" want "+a.n);
            if(a.loop>1) x.mainSource.loop=a.loop;
            x.name=a.id+"  |  "+a.n+"f";
        }
        if(a.size)ensure(x.width===a.size[0] && x.height===a.size[1],"dims");
        x.parentFolder=folders[a.folder];x.comment="AS.A."+a.id;
        items["_"+a.id]=x;
    }
    function addOne(c,l,s,idx) {
        var q,propName,v,curve=kCurve(s,"p"),p;
        if(s.a) transform(l,"anchor").setValue(s.a);
        l.comment="AS.L."+idx+(s.comment ? "  /  "+s.comment : "");
        l.name=s.name;l.label=s.label;
        l.startTime=s.start/fps;
        if(s.remap){
            l.timeRemapEnabled=true;
            var tm=l.property("ADBE Time Remapping");
            // Set keys first so deleting the defaults cannot disable the property.
            var times={},keys=[],row;
            for(var i=0;i<s.remap.length;i++){
                row=s.remap[i];tm.setValueAtTime(row[0]/fps,row[1]/fps);times[String(row[0])]=true;
            }
            for(i=tm.numKeys;i>=1;i--){
                if(!times[String(Math.round(tm.keyTime(i)*fps))])tm.removeKey(i);
            }
            for(i=1;i<=tm.numKeys;i++)tm.setInterpolationTypeAtKey(i,KeyframeInterpolationType.LINEAR,KeyframeInterpolationType.LINEAR);
        }
        l.inPoint=s.f/fps;l.outPoint=s.t/fps;
        if(s.visible===false)l.enabled=false;
        if(!l.hasVideo)return;
        if(s.mode) l.blendingMode=BlendingMode[s.mode];
        if(s.motion) {c.motionBlur=true;l.motionBlur=true;}
        for(propName in attr) if(attr.hasOwnProperty(propName)){
            v=s[propName];if(typeof v==="undefined")continue;
            state=shortId+" "+propName;
            q=transform(l,attr[propName]);
            setProp(q,v,kCurve(s,propName),propName);
        }
        if(s.mask)mask(l,s);
        if(s.adjust)l.adjustmentLayer=true;
        effects(l,s,c);
        if(s.motion && !s.remap)l.motionBlur=true;
    }
    function kCurve(s,key){return typeof s.curve==="string"?s.curve:(s.curve[key]||"linear");}
    function build(){
        var a,b,g,i,j,c,s,l,folder,master,fn;
        for(a in d.folders) if(d.folders.hasOwnProperty(a))folders[a]=project.items.addFolder(d.folders[a]);
        for(i=0;i<d.assets.length;i++)source(d.assets[i]);
        for(i=0;i<d.comps.length;i++){
            a=d.comps[i];state="create "+a.id;
            c=project.items.addComp(a.name,a.w,a.h,1,a.n/fps,fps);
            c.comment="AS.C."+a.id;
            if(a.id!==d.master)c.parentFolder=folders[a.folder];
            items["_"+a.id]=c;c.motionBlur=false;c.shutterAngle=132;
            for(j=0;j<a.marks.length;j++){
                c.markerProperty.setValueAtTime(a.marks[j][0]/fps,new MarkerValue(a.marks[j][1]));
            }
        }
        for(i=0;i<d.comps.length;i++){
            a=d.comps[i];c=items["_"+a.id];state="populate "+a.id;
            var chain=[],p;
            for(j=0;j<a.layers.length;j++){
                s=a.layers[j];shortId=a.id+"_"+j+"_"+s.name.substring(0,12);state=shortId;
                if(s.kind==="shape")l=shapeLayer(c,s);
                else if(s.kind==="text"){
                    if(!checkedFonts["_"+s.font]){ensure(app.fonts.getFontsByPostScriptName(s.font).length>0,"font "+s.font);checkedFonts["_"+s.font]=true;}
                    l=textLayer(c,s);
                }else if(s.kind==="src"){
                    ensure(items["_"+s.src]!==undefined,"no source "+s.src);
                    l=c.layers.add(items["_"+s.src]);
                }else if(s.kind==="null"){
                    l=c.layers.addNull(c.duration);l.source.parentFolder=folders.x;
                }else throw new Error("bad kind");
                addOne(c,l,s,j);
                chain.push(l);
            }
            for(j=0;j<a.layers.length;j++)if(typeof a.layers[j].parent==="number")chain[j].setParentWithJump(chain[a.layers[j].parent]);
        }
        master=items["_"+d.master];
        master.time=0;
        master.openInViewer();
    }
    function verifyProp(q,rows,key,curve){
        if(!keyable(rows))return;
        ensure(q.numKeys===rows.length,"key count "+key);
        var i,row,v,j,h;
        for(i=1;i<=rows.length;i++){
            row=rows[i-1];
            ensure(Math.abs(q.keyTime(i)*fps-row[0])<.015,"time "+key);
            v=q.keyValue(i);if(row.length===2)v=[v];
            for(j=1;j<row.length;j++){
                var want=key==="remap" ? row[j]/fps : row[j];
                ensure(Math.abs(v[j-1]-want)<.04,"key "+key+" "+i+" "+v[j-1]+" "+want);
            }
            if(key!=="fx" && key!=="remap" && i<rows.length){
                h=curve==="smooth"?KeyframeInterpolationType.BEZIER:(curve==="hold"?KeyframeInterpolationType.HOLD:KeyframeInterpolationType.LINEAR);
                ensure(q.keyOutInterpolationType(i)===h,"interpolation "+key);
            }
        }
        count.keys+=rows.length;
    }
    /*LIVE*/
    /*TRIALS*/
    /*ACTORS*/
    function inspect(){
        project=app.project;
        var tbl={},l,c,i,j,k,a,s,v,e,attrKey,layer,sourceCount=0;
        for(i=1;i<=project.numItems;i++){
            v=project.item(i);
            if(v instanceof CompItem || v instanceof FootageItem)tbl[v.comment]=v;
            if(v instanceof FootageItem) {
                ensure(!v.footageMissing,"Missing media "+v.name);
                if(v.comment.substr(0,5)==="AS.A."){
                    ensure(v.file && v.file.exists,"unresolved "+v.name);
                    var prefix=new Folder(mediaRoot).fsName.toLowerCase()+String.fromCharCode(92);
                    ensure(v.file.fsName.toLowerCase().indexOf(prefix)===0,"relink "+v.name);
                    sourceCount++;
                }
            }
        }
        ensure(sourceCount===d.assets.length,"media count");
        liveCheck(tbl);
        for(i=0;i<d.comps.length;i++){
            a=d.comps[i];c=tbl["AS.C."+a.id];state="audit_"+a.id;
            ensure(c && c.numLayers===a.layers.length && c.width===a.w && c.height===a.h && Math.abs(c.duration*fps-a.n)<.015,"composition");
            ensure(c.name===a.name,"indexed comp name");
            ensure(c.markerProperty.numKeys===a.marks.length,"markers");
            for(j=0;j<a.layers.length;j++){
                s=a.layers[j];l=c.layer(c.numLayers-j);
                state="check_"+a.id+"_"+j+"_"+s.name.substring(0,12);
                count.layers++;
                ensure(l.name===s.name && l.comment.split("  /  ")[0]==="AS.L."+j,"indexed layer name or slot");
                ensure(!l.locked,"locked");
                if(typeof s.parent==="number")ensure(l.parent && l.parent.index===c.numLayers-s.parent,"binding");
                if(s.mask){
                    var mask0=l.property("ADBE Mask Parade").property(1);
                    ensure(mask0 && mask0.property("ADBE Mask Shape").value.vertices.length===s.mask.length,"mask vertices");
                    if(s.cutout)ensure(mask0.maskMode===MaskMode.SUBTRACT,"subtract");
                }
                if(s.visible===false)ensure(!l.enabled,"optional visibility");
                var op=liveOp(a.id,j),span=op&&op.trim ? op.trim : [s.f,s.t];
                ensure(Math.abs(l.inPoint*fps-span[0])<.05 && Math.abs(l.outPoint*fps-span[1])<.05,"trim "+Math.round(l.inPoint*fps)+" "+Math.round(l.outPoint*fps));
                if(s.kind==="text"){
                    count.text++;
                    var txt=sourceText(l).value;
                    ensure(txt.text===s.text.replace(/\r\n|\n/g,"\r"),"text");
                    if(!tryText){tryText=l; sampleText=[c.comment,l.index];}
                }
                if(s.kind==="shape"){
                    count.shape++;
                    ensure(l.property("ADBE Root Vectors Group").numProperties===s.shapes.length,"vector paths");
                }
                if(s.kind==="src")ensure(op&&op.bank ? l.source.comment===op.bank : (l.source.comment==="AS.C."+s.src || l.source.comment==="AS.A."+s.src),"source mismatch");
                if(!l.hasVideo)continue;
                for(k in attr)if(attr.hasOwnProperty(k)&&keyable(s[k])) {
                    var prop=transform(l,attr[k]);ensure(prop.expressionEnabled===!!(op&&op.expr[k]),"expression");
                    verifyProp(prop,s[k],k,kCurve(s,k));
                    if(k==="p"&&!tryKey){tryKey=prop;sampleKey=[c.comment,l.index];}
                }
                if(s.remap)verifyProp(l.property("ADBE Time Remapping"),s.remap,"remap","linear");
                if(s.effects) {
                    var effects=l.property("ADBE Effect Parade");
                    ensure(effects.numProperties===s.effects.length+(op?op.controls.length:0),"effects");
                    for(var z=0;z<s.effects.length;z++){
                        e=effects.property(z+1);ensure(e.matchName===s.effects[z][0],"effect match");
                        var vals=s.effects[z][1];
                        for(var no in vals)if(vals.hasOwnProperty(no)&&keyable(vals[no]))verifyProp(e.property(parseInt(no,10)),vals[no],"fx","linear");
                        count.effects++;
                    }
                }
            }
        }
        inspectActors(tbl);
        liveTrials(tbl);
        // Destructive edit checks run only on a throw-away copy of the reopened project.
        if(tryText){
            var tp=sourceText(tryText),td=tp.value;td.text="AE_REOPEN_TEST";tp.setValue(td);
            ensure(tp.value.text==="AE_REOPEN_TEST","manual text edit");
        }
        if(tryKey){
            var kv=tryKey.keyValue(1),old=kv[0];kv[0]+=7;sampleKey.push(kv[0]);tryKey.setValueAtKey(1,kv);
            ensure(Math.abs(tryKey.keyValue(1)[0]-old-7)<.01,"manual key edit");
        }
        for(i=0;i<d.trials.length;i++){
            var test=d.trials[i];
            l=tbl[test.comp].layer(test.index);
            if(test.op==="icon"){
                var replacement=tbl["AS.C."+test.target] || tbl["AS.A."+test.target];
                ensure(replacement && l.source.comment!==replacement.comment,"alternate image");
                l.replaceSource(replacement,false);
                test.expected=replacement.comment;
            }else if(test.op==="switch"){
                test.expected=!l.enabled;
                l.enabled=test.expected;
            }else if(test.op==="wheel"){
                var turn=transform(l,"rotation");
                test.expected=turn.keyValue(2)+7;
                turn.setValueAtKey(2,test.expected);
            }
        }
        project.items.addFolder("KPAUDIT_C"+d.comps.length+"_L"+count.layers+"_K"+count.keys+"_T"+count.text+"_S"+count.shape+"_E"+count.effects+"_M"+sourceCount+"_EDIT"+(tryKey?1:0)+(tryText?1:0));
    }
    if(!app.project || app.project.file || app.project.numItems!==0 || app.project.dirty || (d.reopen?!dest.exists:dest.exists) || proof.exists)return;
    app.exitAfterLaunchAndEval=true;
    app.beginSuppressDialogs();
    var before=app.disableRendering;
    try{
        if(!d.reopen){
            app.disableRendering=true;
            if(d.fromCopy){state="isolated_input"; project=app.open(new File(d.fromCopy));}
            else build();
            liveBuild();
            app.disableRendering=before;
            state="Save_"+d.master;
            project.save(dest);ensure(dest.exists,"No AEP file");
            project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        }
        state="Open_"+d.master;
        app.open(dest);
        inspect();
        state="proof";
        var editCopy=new File(dir+"edited.aep");
        app.project.save(editCopy);
        app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        state="verify_edit";
        var edited=app.open(editCopy), found={};
        for(var itemNo=1;itemNo<=edited.numItems;itemNo++){
            var item=edited.item(itemNo);
            if(item instanceof CompItem)found[item.comment]=item;
        }
        if(count.text>0){
            ensure(sampleText && sourceText(found[sampleText[0]].layer(sampleText[1])).value.text==="AE_REOPEN_TEST","text persist");
        }
        if(sampleKey){
            ensure(Math.abs(transform(found[sampleKey[0]].layer(sampleKey[1]),"position").keyValue(1)[0]-sampleKey[2])<.01,"move persist");
        }
        for(var ti=0;ti<d.trials.length;ti++){
            var trial=d.trials[ti],checkLayer=found[trial.comp].layer(trial.index);
            if(trial.op==="icon")ensure(checkLayer.source.comment===trial.expected,"replacement persist");
            if(trial.op==="switch")ensure(checkLayer.enabled===trial.expected,"visibility persist");
            if(trial.op==="wheel")ensure(Math.abs(transform(checkLayer,"rotation").keyValue(2)-trial.expected)<.01,"wheel speed persist");
        }
        state="issue_receipt";
        edited.items.addFolder("AE_STUDIO_EDIT_PROOF_DONE");
        edited.save(proof);
        ensure(proof.exists,"save verification receipt");
    } catch(ex){
        var msg=("ERROR_"+state+"_L"+ex.line+"_"+String(ex.message||ex)).replace(/[^\w\u4e00-\u9fff-]/g,"_").substr(0,120);
        try{app.project.save(new File(dir+msg+".aep"));}catch(skip){}
        app.exitCode=1000+ex.line;
    } finally {
        app.disableRendering=before;
        if(app.project){try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(skip2){}}
        app.endSuppressDialogs(false);
    }
})(/*DATA*/);
