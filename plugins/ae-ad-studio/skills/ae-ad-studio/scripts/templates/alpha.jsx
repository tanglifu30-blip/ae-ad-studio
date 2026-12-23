// Measure the visible result of a badge alone, rendered over two calibrated mattes.
(function(d){
 if(!app.project||app.project.file||app.project.numItems||app.project.dirty)return;
 var out=File($.fileName).parent.fsName+"/",src=new File(d.file),proof=new File(out+"alpha.aep");
 if(!src.exists||proof.exists)return;
 app.exitAfterLaunchAndEval=true;app.beginSuppressDialogs();
 try{
   var p=app.open(src),base=null,i,j;
   for(i=1;i<=p.numItems;i++){
     var item=p.item(i);
     if(item instanceof CompItem&&item.comment==="AS.C."+d.master)base=item;
   }
   if(!base)throw Error("master");
   var isolated=base.duplicate(),enabled={};
   for(i=0;i<d.keep.length;i++)enabled["_"+d.keep[i]]=true;
   for(i=1;i<=isolated.numLayers;i++){
     var layer=isolated.layer(i),idx=isolated.numLayers-i;
     if(!enabled["_"+idx])layer.enabled=false;
     else if(layer.comment.split("  /  ")[0]!=="AS.L."+idx)throw Error("layer identity");
   }
   var w=base.width,h=base.height,c=p.items.addComp("AE_ALPHA_PROOF",w*2,h,1,base.duration,base.frameRate);
   var left=c.layers.addSolid([0,0,0],"black",w,h,1,c.duration);
   left.property("ADBE Transform Group").property("ADBE Position").setValue([w/2,h/2]);
   var right=c.layers.addSolid([1,1,1],"white",w,h,1,c.duration);
   right.property("ADBE Transform Group").property("ADBE Position").setValue([w*1.5,h/2]);
   for(j=0;j<2;j++){
     var view=c.layers.add(isolated);
     view.property("ADBE Transform Group").property("ADBE Position").setValue([(j+.5)*w,h/2]);
   }
   p.items.addFolder("AE_ALPHA_READY");
   p.save(proof);
 }catch(e){try{app.project.save(new File(out+"ERROR_ALPHA_"+e.line+".aep"));}catch(_1){}}
 finally{try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(_2){}app.endSuppressDialogs(false);}
})(/*INPUT*/);

