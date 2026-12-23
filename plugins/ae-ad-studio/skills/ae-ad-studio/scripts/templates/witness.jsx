(function(d){
 if(!app.project||app.project.file||app.project.numItems||app.project.dirty)return;
 var out=File($.fileName).parent.fsName+"/",src=new File(d.file),proof=new File(out+"hidden.aep");
 if(!src.exists||proof.exists)return;
 app.exitAfterLaunchAndEval=true;app.beginSuppressDialogs();
 try{
  var p=app.open(src),table={},i,comp;
  for(i=1;i<=p.numItems;i++){
    var item=p.item(i);
    if(item instanceof CompItem)table[item.comment]=item;
  }
  for(i=0;i<d.hide.length;i++){
    var rec=d.hide[i];comp=table["AS.C."+rec[0]];
    if(!comp)throw Error("missing comp");
    var layer=comp.layer(comp.numLayers-rec[1]);
    if(layer.comment.split("  /  ")[0]!=="AS.L."+rec[1])throw Error("layer identity");
    layer.enabled=false;
  }
  p.items.addFolder("HIDDEN_CHECK_"+d.hide.length);
  p.save(proof);
 }catch(e){try{app.project.save(new File(out+"ERROR_HIDE_"+e.line+".aep"));}catch(_1){}}
 finally{try{app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}catch(_2){}app.endSuppressDialogs(false);}
})(/*INPUT*/);

