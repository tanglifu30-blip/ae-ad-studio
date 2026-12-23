    // Sample the reopened AE positions. Never clamp the designer's future edits.
    function liveFormation(rows,lookup,fps){
        var pairs=0,frames=0,low=1e20,high=0,stagger=0;
        for(var j=0;j<rows.length;j++){
            var row=rows[j],props=[],i,f;
            for(i=0;i<row.actors.length;i++){
                var actor=lookup(row.actors[i]);
                if(actor.parent||actor.inPoint*fps>row.start+.001||actor.outPoint*fps<row.end-.001)
                    throw new Error("formation unavailable "+j+"_"+i);
                props.push(actor.property("ADBE Transform Group").property("ADBE Position"));
            }
            for(f=row.start;f<row.end;f++){
                var prev=null;
                for(i=0;i<props.length;i++){
                    var pt=props[i].valueAtTime(f/fps,false);
                    if(props[i].expressionError||!isFinite(pt[0])||!isFinite(pt[1]))throw new Error("formation sample F"+f);
                    if(prev){
                        var dx=pt[0]-prev[0],dy=Math.abs(pt[1]-prev[1]);
                        if(dx<row.min_x-.01||dx>row.max_x+.01||dy>row.max_y+.01)
                            throw new Error("formation_"+j+"_lane"+i+"_F"+f+"_x"+Math.round(dx)+"_y"+Math.round(dy));
                        low=Math.min(low,dx);high=Math.max(high,dx);stagger=Math.max(stagger,dy);pairs++;
                    }
                    prev=pt;
                }
                frames++;
            }
        }
        return "ASLANES_"+frames+"_"+pairs+"_"+Math.round(low*100)+"_"+Math.round(high*100)+"_"+Math.round(stagger*100)+"_END";
    }
