(function(d){
    // Called only in a new AE process. Build isolated alternatives inside a disposable project.
    if(!app.project || app.project.file || app.project.numItems || app.project.dirty)return;
    var dir=File($.fileName).parent.fsName+"/", src=new File(d.file), out=new File(dir+"separate.aep");
    if(!src.exists || out.exists)return;
    app.exitAfterLaunchAndEval=true;
    app.beginSuppressDialogs();
    function check(v,key){if(!v)throw Error(key);}
    try {
        var p=app.open(src), map={}, i, j, k, c, step, row, layer, id, copy, clones;
        for(i=1;i<=p.numItems;i++){
            c=p.item(i);
            if(c instanceof CompItem && c.comment.indexOf("AS.C.")===0){
                check(!map[c.comment],"duplicate");
                map[c.comment]=c;
            }
        }
        var original=map["AS.C."+d.master], stack=[original], switched=0;
        check(original && original.width===d.w && original.height===d.h && Math.abs(original.frameRate-d.fps)<.002,"format");
        for(i=0;i<d.alternatives.length;i++){
            clones={};
            for(j=0;j<d.alternatives[i].length;j++){
                step=d.alternatives[i][j];
                id="AS.C."+step.comp;
                check(map[id] && map[id].numLayers===step.n,"composition");
                copy=map[id].duplicate();
                copy.name="AS_LANE_"+i+"_"+j;
                for(k=0;k<step.changes.length;k++){
                    row=step.changes[k];
                    layer=copy.layer(copy.numLayers-row[0]);
                    check(layer.comment.split("  /  ")[0]==="AS.L."+row[0],"layer");
                    if(row[1]===null){
                        check(layer.enabled,"disabled");
                        layer.enabled=false;
                        switched++;
                    } else {
                        check(layer.source.comment==="AS.C."+row[1] && clones["AS.C."+row[1]],"chain");
                        layer.replaceSource(clones["AS.C."+row[1]],false);
                    }
                }
                clones[id]=copy;
            }
            check(clones["AS.C."+d.master],"root");
            stack.push(clones["AS.C."+d.master]);
        }
        check(switched===d.switched,"count");
        var fps=original.frameRate, reel=p.items.addComp(d.name,d.w,d.h,original.pixelAspect,d.frames/fps,fps);
        var at=0;
        for(i=0;i<d.segments.length;i++){
            row=d.segments[i];
            layer=reel.layers.add(stack[row[0]]);
            layer.startTime=(at-row[1])/fps;
            layer.inPoint=at/fps;
            at+=row[2];
            layer.outPoint=at/fps;
            if(layer.hasAudio)layer.audioEnabled=false;
        }
        check(at===d.frames,"frames");
        p.items.addFolder(d.marker);
        p.save(out);
    }catch(e){try{app.project.save(new File(dir+"ERROR_BATCH_"+e.line+".aep"));}catch(ignore){}}
    finally{try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(ignore2){}app.endSuppressDialogs(false);}
})(/*INPUT*/);
