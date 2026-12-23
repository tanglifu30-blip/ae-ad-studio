(function(src){
 if(!app.project||app.project.file||app.project.numItems||app.project.dirty)return;
 var out=File($.fileName).parent.fsName+"/",f=new File(src),proof=new File(out+"proof.aep");
 if(!f.exists||proof.exists)return;
 app.exitAfterLaunchAndEval=true;app.beginSuppressDialogs();
 try{
   var p=app.open(f),i,k,c,v,n=0,ls=0,tts=0,animated=0,footage=0,missing=0,outside=0,video=0;
   var prefix=f.parent.fsName.toLowerCase()+String.fromCharCode(92);
   for(i=1;i<=p.numItems;i++){
     v=p.item(i);
     if(v instanceof CompItem){
       n++;ls+=v.numLayers;
       for(k=1;k<=v.numLayers;k++){
          var l=v.layer(k),tr=l.property("ADBE Transform Group");
          if(l.property("ADBE Text Properties"))tts++;
          if(tr && (tr.property("ADBE Position").numKeys || tr.property("ADBE Rotate Z").numKeys || tr.property("ADBE Scale").numKeys || tr.property("ADBE Opacity").numKeys))animated++;
       }
     }else if(v instanceof FootageItem){
       if(v.footageMissing)missing++;
       if(v.file){
          footage++;
          if(v.file.fsName.toLowerCase().indexOf(prefix)!==0)outside++;
          if(/\.(mp4|mov|avi|mkv|mxf|webm)$/i.test(v.file.name))video++;
       }
     }
   }
   p.items.addFolder("AEINSPECT_C"+n+"_L"+ls+"_T"+tts+"_A"+animated+"_F"+footage+"_M"+missing+"_O"+outside+"_V"+video);
   p.save(proof);
 }catch(e){try{app.project.save(new File(out+"ERROR_INSPECT_"+e.line+".aep"));}catch(_){}}
 finally{try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(_2){}app.endSuppressDialogs(false);}
})(/*INPUT*/);
