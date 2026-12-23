    // Actor evidence is read from the reopened project, before any edit trial.
    function inspectActors(tbl) {
        var req=d.actorGuard;
        if(!req)return;
        var protectedIds={},actions={},comps={},a,l,s,comp,i,j,k,h,q,m,u,v,f,slots={},cp,pt,parent;
        var actual=[0,0,0,0,0,0,0];
        function allowed(x,key){var op=liveOp(x.containingComp.comment.substring(5),x.containingComp.numLayers-x.index);return !!(op&&op.expr[key]);}
        function fixed(prop,want,declared) {
            ensure(prop && (!prop.expressionEnabled || declared) && prop.numKeys===0,"unexpected animation");
            var read=declared?prop.valueAtTime(0,true):prop.value;
            if(want instanceof Array) {
                for(var z=0;z<want.length;z++)ensure(Math.abs(read[z]-want[z])<.002,"static vector");
            }else ensure(Math.abs(read-want)<.002,"static value");
        }
        function physical(x,spec,scene) {
            ensure(x.enabled && !x.adjustmentLayer && !x.threeDLayer && !x.timeRemapEnabled &&
                   !x.motionBlur && !x.frameBlending && !x.isTrackMatte && !x.hasTrackMatte,"processed footage");
            ensure(x.blendingMode===BlendingMode.NORMAL && Math.abs(x.stretch-100)<.001,"blend or stretch");
            var op=liveOp(scene.comment.substring(5),scene.numLayers-x.index);
            ensure(!x.property("ADBE Mask Parade").numProperties && x.property("ADBE Effect Parade").numProperties===(op?op.controls.length:0),"mask or effect");
            ensure(Math.abs(scene.frameRate-fps)<.001 && Math.abs(x.startTime*fps-spec.start)<.02,"timing");
            ensure(x.source && (x.source.comment==="AS.A."+spec.src || x.source.comment==="AS.C."+spec.src),"wrong source");
            fixed(transform(x,"rotation"),0,allowed(x,"r"));
        }
        function linked(x,spec,entry) {
            var ancestor=x.parent;
            if(typeof spec.parent!=="number"){ensure(!ancestor,"extra parent");return;}
            ensure(ancestor && ancestor.index===entry.layers.length-spec.parent,"parent");
        }
        function basic(x,spec) {
            var key,pr;
            for(key in attr)if(attr.hasOwnProperty(key)){
                pr=transform(x,attr[key]);
                ensure(pr && pr.expressionEnabled===allowed(x,key),"transform expression");
                if(!keyable(spec[key]))fixed(pr,spec[key],allowed(x,key));
            }
            if(spec.a)fixed(transform(x,"anchor"),spec.a);
        }
        function ancestry(x,spec,entry) {
            linked(x,spec,entry);
            while(x.parent) {
                x=x.parent;spec=entry.layers[entry.layers.length-x.index];
                basic(x,spec);linked(x,spec,entry);
                if(spec.kind==="null")ensure(x.nullLayer,"path controller");
            }
        }
        for(i=0;i<req.assets.length;i++)protectedIds["_"+req.assets[i]]=true;
        for(i=0;i<req.actions.length;i++)actions["_"+req.actions[i]]=true;
        for(i=0;i<d.assets.length;i++){
            a=d.assets[i];
            if(!protectedIds["_"+a.id])continue;
            state="R13_CLIP_"+a.id;
            v=tbl["AS.A."+a.id];
            ensure(v instanceof FootageItem && !v.footageMissing && !v.useProxy && v.hasVideo && !v.mainSource.isStill,"source");
            ensure(v.file.fsName.toLowerCase()===(new File(mediaRoot+a.path)).fsName.toLowerCase(),"source path");
            ensure(v.width===a.size[0] && v.height===a.size[1] && Math.abs(v.frameRate-fps)<.001,"size or fps");
            ensure(v.mainSource.loop===a.loop && Math.abs(v.duration*v.frameRate-a.n*a.loop)<.49,"length or loop");
            actual[0]++;slots["_"+a.id]=a.n;
        }
        for(i=0;i<d.comps.length;i++){
            cp=d.comps[i];comps["_"+cp.id]=cp;comp=tbl["AS.C."+cp.id];
            for(j=0;j<cp.layers.length;j++){
                s=cp.layers[j];
                if(s.kind!=="src" || !protectedIds["_"+s.src])continue;
                state="R13_"+cp.id+"_"+j;
                l=comp.layer(comp.numLayers-j);
                physical(l,s,comp);basic(l,s);ancestry(l,s,cp);
                fixed(transform(l,"opacity"),100);
                q=transform(l,"scale");
                fixed(q,s.s);
                ensure(q.value[0]>0 && Math.abs(q.value[0]-q.value[1])<.001,"PNG scaling");
                if(actions["_"+s.src])ensure(Math.abs(l.inPoint-l.startTime)*fps<.02 &&
                          Math.abs((l.outPoint-l.inPoint)*fps-slots["_"+s.src])<.02,"clipped action");
                actual[1]++;
            }
        }
        for(i=0;i<req.instances.length;i++){
            u=req.instances[i];cp=comps["_"+u.comp];comp=tbl["AS.C."+u.comp];
            state="R14_"+u.comp+"_"+u.index;
            s=cp.layers[u.index];l=comp.layer(comp.numLayers-u.index);
            physical(l,s,comp);basic(l,s);ancestry(l,s,cp);
            ensure(l.source.comment==="AS.C."+u.src,"body precomp");
            q=transform(l,"scale");
            ensure(q.expressionEnabled===allowed(l,"s"),"scale expression");
            for(j=1;j<q.numKeys;j++)ensure(q.keyOutInterpolationType(j)===KeyframeInterpolationType.HOLD,"flip interpolation");
            h=0;actual[2]++;
            for(f=s.f;f<s.t;f++){
                if(h+1<u.keys.length && f>=u.keys[h+1][0]){h++;actual[4]++;}
                pt=q.valueAtTime(f/fps,false);
                ensure(Math.abs(pt[1]-u.magnitude)<.002 && Math.abs(pt[0]-u.keys[h][1]*u.magnitude)<.002,"wrong facing "+f);
                actual[3]++;
                if(pt[0]<0)actual[5]++;
            }
            for(j=0;j<u.links.length;j++){
                k=u.links[j];v=comp.layer(comp.numLayers-k);m=cp.layers[k];
                linked(v,m,cp);basic(v,m);
                ensure(v.parent && (v.parent.index===l.index || (l.parent && v.parent.index===l.parent.index)),"unbound overlay");
                if(v.parent.index===l.index)ensure(u.keys.length===1 && u.keys[0][1]>0,"mirrored attachment");
                actual[6]++;
            }
        }
        state="actor_totals";
        for(i=0;i<actual.length;i++)ensure(actual[i]===req.expected[i],"evidence "+i);
        project.items.addFolder("KPACTORS_"+actual.join("_")+"_END");
    }

