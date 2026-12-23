// 0.7.0 Add independent opening comps in a COPY of an AS project.
// Reuse the installed native property writers, including their frame rounding.
(function(d){
 /*LIBRARY*/
 var src=new File(d.fromCopy), dest=new File(d.output);
 if(!app.project||app.project.file||app.project.numItems!==0||app.project.dirty||dest.exists||!src.exists||proof.exists)return;
 app.exitAfterLaunchAndEval=true;
 app.beginSuppressDialogs();var before=app.disableRendering;
 var book={},baseSize=0,total=0;
 function index(relink){
   items={};var i,v,tag,key,f;
   var n=0,ls=0,ft=0;
   for(i=1;i<=project.numItems;i++){
      v=project.item(i);tag=v.comment||"";
      if(v instanceof CompItem){
        n++;ls+=v.numLayers;
        if(tag.indexOf('AS.C.')===0)items['_'+tag.substr(5)]=v;
      }else if(v instanceof FootageItem){
        if(tag.indexOf('AS.A.')===0){
          key=tag.substr(5);f=new File(mediaRoot+d.files[key]);state='link_'+key;
          ensure(f.exists&&d.files[key],"missing");
          if(relink)v.replace(f);
          ensure(!v.footageMissing && v.file && v.file.fsName.toLowerCase()===f.fsName.toLowerCase(),'media');
          items['_'+key]=v;ft++;
        }else{ensure(!v.footageMissing&&!v.file,'unexpected footage');}
      }
   }
   ensure(ft===d.nfiles,'filecount');
   return [n,ls,ft];
 }
 function matchBase(){
   for(var i=0;i<d.original.length;i++){
     var expected=d.original[i],v=items["_"+expected[0]];
     state="original_"+expected[0];ensure(v&&v.numLayers===expected[1]&&v.name===expected[2]&&Math.abs(v.duration*fps-expected[3])<.02,"base structure");
   }
 }
 function apply(){
   var i,a,c,j,s,l,shortId;
   for (var name in d.folders)if(d.folders.hasOwnProperty(name)&&name!=='root'){
     if(name==='x')continue;
     folders[name]=project.items.addFolder(d.folders[name]);
   }
   for(i=0;i<d.comps.length;i++){
      a=d.comps[i];state="create_"+a.id;
      ensure(!items["_"+a.id],"collision");
      c=project.items.addComp(a.name,a.w,a.h,1,a.n/fps,fps);
      c.comment="AS.C."+a.id;c.label=a.label||9;
      if(a.folder!=="root")c.parentFolder=folders[a.folder];
      items["_"+a.id]=c;c.motionBlur=false;c.shutterAngle=120;
      for(j=0;j<a.marks.length;j++)c.markerProperty.setValueAtTime(a.marks[j][0]/fps,new MarkerValue(a.marks[j][1]));
   }
   for(i=0;i<d.comps.length;i++){
      a=d.comps[i];c=items["_"+a.id];var chain=[];
      for(j=0;j<a.layers.length;j++){
       s=a.layers[j];state=a.id+"_"+j+"_"+s.name.substring(0,10);
       if (s.kind==="shape")l=shapeLayer(c,s);
       else if(s.kind==="text"){
         ensure(app.fonts.getFontsByPostScriptName(s.font).length>0,'font '+s.font);
         l=textLayer(c,s);
       }else if(s.kind==="src"){
         ensure(items["_"+s.src]!==undefined,'missing '+s.src);
         l=c.layers.add(items["_"+s.src]);
       }else if(s.kind==="null"){if(!folders.x)folders.x=project.items.addFolder(d.folders.x);l=c.layers.addNull(c.duration);l.source.parentFolder=folders.x;}
       else throw new Error('unknown');
       addOne(c,l,s,j);
       if(s.mute&&l.hasAudio)l.audioEnabled=false;
       if(s.audio_only){l.enabled=false;l.audioEnabled=true;}
       if(s.locked)l.locked=true;
       chain.push(l);
      }
      for(j=0;j<a.layers.length;j++)if(typeof a.layers[j].parent==='number')chain[j].setParentWithJump(chain[a.layers[j].parent]);
   }
   if(d.first){items['_'+d.first].selected=true;try{items['_'+d.first].openInViewer();}catch(ignoreViewer){}}
 }
 function audit(){
   var i,j,v,l,x,a,t,keyed=0,ntexts=0,shapes=0,ts,first;
   var base=index(false);matchBase();
   for(i=0;i<d.comps.length;i++){
      a=d.comps[i];v=items['_'+a.id];state='check_'+a.id;
      ensure(v.name===a.name&&v.numLayers===a.layers.length&&Math.abs(v.duration*fps-a.n)<.02&&v.width===a.w&&v.height===a.h,'comp');
      for(j=0;j<a.layers.length;j++){
         x=a.layers[j];l=v.layer(v.numLayers-j);state='check_'+a.id+'_'+j;
         ensure(l.name===x.name&&Math.abs(l.inPoint*fps-x.f)<.03&&Math.abs(l.outPoint*fps-x.t)<.03,'layer span');
         ensure(Math.abs(l.startTime*fps-x.start)<.03,'start time');
         if(x.kind==='src'){
           ensure(l.source===items['_'+x.src] || l.source.id===items['_'+x.src].id,'source');
           if(x.mute&&l.hasAudio)ensure(!l.audioEnabled,'mute');
           if(x.src===d.sound)ensure(l.audioEnabled,'mix');
           if(a.id.indexOf('film_')===0){
             ensure(!l.timeRemapEnabled&&Math.abs(l.stretch-100)<.001,'film retimed');
             if(l.hasVideo)ensure(l.enabled&&Math.abs(transform(l,"opacity").value-100)<.001,'picture disabled');
           }
         }
         if(x.kind==='text'){
            ts=sourceText(l);ensure(ts.value.text===x.text.replace(/\r\n|\n/g,'\r'),'text');ntexts++;
            if(!tryText){tryText=l;sampleText=[a.id,l.index];}
         }
         if(x.kind==='shape')shapes++;
         var props=['p','o','s','r'];
         if(l.hasVideo)for(var k=0;k<props.length;k++){
           var tag=props[k],keys=x[tag];
           if(keyable(keys)){
             var q=transform(l,attr[tag]);ensure(q.numKeys===keys.length,'keys '+tag);
             for(var h=0;h<keys.length;h++)ensure(Math.abs(q.keyTime(h+1)*fps-keys[h][0])<.03,'key timing');
             keyed+=keys.length;
             if(tag==='p'&&!tryKey&&!l.locked){tryKey=q;sampleKey=[a.id,l.index];}
           }
         }
      }
   }
   return "STUDIO07_C"+base[0]+"_L"+base[1]+"_F"+base[2]+"_T"+ntexts+"_S"+shapes+"_K"+keyed;
 }
 function closeP(){if(app.project)app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);}
 try{
    app.disableRendering=true;
    state='load';project=app.open(src);var old=index(true);matchBase();
    apply();state='save';project.save(dest);ensure(dest.exists,'save');closeP();
    state='master_reopen';project=app.open(dest);var rec=audit();
    var edit=new File(dir+"testing.aep"),pos;
    if(tryText){tryText.locked=false;var txt=sourceText(tryText),doc=txt.value;doc.text='STUDIO_TEST';txt.setValue(doc);}
    if(tryKey){pos=tryKey.keyValue(1);pos[0]+=11;tryKey.setValueAtKey(1,pos);}
    project.save(edit);closeP();
    state='verify_destructive_test_copy';project=app.open(edit);index(false);
    if(sampleText)ensure(sourceText(items['_'+sampleText[0]].layer(sampleText[1])).value.text==='STUDIO_TEST','edit text');
    if(sampleKey)ensure(Math.abs(transform(items['_'+sampleKey[0]].layer(sampleKey[1]),'position').keyValue(1)[0]-pos[0])<.02,'edit position');
    project.items.addFolder(rec+"_EDIT"+(sampleText?1:0)+(sampleKey?1:0)+"_STUDIO07_DONE");
    project.save(proof);ensure(proof.exists,'receipt');
 }catch(ex){
    var msg=("ERROR_"+state+"_L"+ex.line+"_"+String(ex.message||ex)).replace(/[^\w\u4e00-\u9fff-]/g,"_").substr(0,115);
    try{app.project.save(new File(dir+msg+".aep"));}catch(skip){}
    app.exitCode=1000+ex.line;
 }finally{
    app.disableRendering=before;
    try{closeP();}catch(skip2){}
    app.endSuppressDialogs(false);
 }
})(/*DATA*/);
