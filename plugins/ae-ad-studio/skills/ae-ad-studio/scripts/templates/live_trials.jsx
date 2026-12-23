    // Edits below are made after the delivered AEP was saved, closed and reopened.
    // The caller saves its temporary proof elsewhere and never resaves the delivery.
    function liveTrials(tbl){
        if(!d.rig)return;
        var list=d.rig.drills;
        function layer(k){var c=tbl["AS.C."+k[0]];return c.layer(c.numLayers-k[1]);}
        if(d.rig.formations){
            state="formation";
            app.project.items.addFolder(liveFormation(d.rig.formations,layer,fps));
        }
        function at(q,t){
            var v=q.valueAtTime(t,false);
            ensure(q.expressionEnabled&&!q.expressionError&&liveEqual(v,v),"edit evaluation");
            return v;
        }
        function grab(p,t){
            var i=p.numKeys?p.nearestKeyIndex(t):0;
            return {t:t,v:p.valueAtTime(t,true),key:i>0&&Math.abs(p.keyTime(i)-t)*fps<.0001,empty:!p.numKeys};
        }
        function restore(p,s){
            if(s.key)p.setValueAtTime(s.t,s.v);
            else p.removeKey(p.nearestKeyIndex(s.t));
            if(s.empty&&!p.numKeys)p.setValue(s.v);
        }
        for(var i=0;i<list.length;i++){
            var a=list[i],src=layer(a.source),watch=layer(a.watch),t=a.at/fps,q,v,r,x,b;
            state="trial_"+a.kind+"_"+a.source[0]+"_"+a.source[1]+"_F"+a.at;
            if(a.kind==="gun"){
                var selector=src.property("ADBE Effect Parade").property("武器档位").property(1);
                q=liveField(watch,"o");v=at(q,t);
                ensure(selector.numKeys>=2&&selector.keyValue(1)===1&&v>0,"switch before");
                selector.setValueAtKey(1,2);
                ensure(Math.abs(at(q,t))<.001,"switch after");
                selector.setValueAtKey(1,1);
                ensure(liveEqual(at(q,t),v),"switch restore");
            }else{
                var p=liveField(src,"p"),s=grab(p,t),pt=s.v;
                if(a.kind==="turn"){
                    var prev=grab(p,(a.at-1)/fps);
                    q=liveField(watch,"s");
                    p.setValueAtTime(prev.t,prev.v);
                    p.setValueAtTime(t,[pt[0]-4096,pt[1]]);
                    x=at(q,t)[0];
                    p.setValueAtTime(t,[pt[0]+4096,pt[1]]);
                    b=at(q,t)[0];
                    ensure(x*a.native<0&&b*a.native>0&&Math.abs(x+b)<.005,"flipped size or sign");
                    restore(p,s);restore(p,prev);
                }else{
                    q=liveField(watch,"p");v=at(q,t);
                    var fx=a.fx?liveField(layer(a.fx),"p"):null,oldFx=fx?at(fx,t):null;
                    p.setValueAtTime(t,[pt[0]+17,pt[1]-11]);r=at(q,t);
                    ensure(!liveEqual(r,v),"no response");
                    if(fx){
                        var nextFx=at(fx,t);
                        if(a.parented)ensure(liveEqual(oldFx,nextFx),"double following");
                        else ensure(liveEqual([r[0]-v[0],r[1]-v[1]],[nextFx[0]-oldFx[0],nextFx[1]-oldFx[1]]),"impact residual");
                    }
                    restore(p,s);
                    ensure(liveEqual(at(q,t),v),"link restore");
                }
            }
        }
        app.project.items.addFolder("ASDRILL_"+list.length+"_END");
    }
