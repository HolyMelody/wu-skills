
(function(){
  var bar=document.getElementById('bar'),
      jump=document.getElementById('jump'),
      panel=document.getElementById('jumpPanel'),
      btnToc=document.getElementById('btnToc'),
      btnTop=document.getElementById('btnTop'),
      toc=document.querySelector('nav.toc');
  var chs=[].slice.call(document.querySelectorAll('.chapter'));

  // 把章节列表搬进浮动面板
  var src=document.querySelector('nav.toc .tocch');
  panel.innerHTML='<div class="ph">跳到</div>'+(src?src.innerHTML:'');
  var links=[].slice.call(panel.querySelectorAll('a'));

  // 章末换章
  chs.forEach(function(ch,i){
    function title(k){
      var h=chs[k]&&chs[k].querySelector('h2');
      return h?h.textContent.replace(/\\s+/g,' ').trim():'';
    }
    var d=document.createElement('div');d.className='chnav';
    d.innerHTML=
      (i>0?'<a href="#'+chs[i-1].id+'"><span class="k">上一章</span>'+title(i-1)+'</a>':'<span></span>')+
      (i<chs.length-1?'<a class="nx" href="#'+chs[i+1].id+'"><span class="k">下一章</span>'+title(i+1)+'</a>':'');
    ch.appendChild(d);
  });

  // 当前位置
  var cur=-1;
  function mark(){
    var y=window.scrollY+140,n=-1;
    for(var i=0;i<chs.length;i++){ if(chs[i].offsetTop<=y) n=i; }
    if(n===cur)return; cur=n;
    links.forEach(function(a,k){a.classList.toggle('cur',k===n)});
  }
  function onScroll(){
    var h=document.documentElement;
    var p=h.scrollTop/Math.max(1,(h.scrollHeight-h.clientHeight));
    bar.style.width=(p*100).toFixed(2)+'%';
    jump.classList.toggle('on',h.scrollTop>520);
    mark();
  }
  document.addEventListener('scroll',onScroll,{passive:true});onScroll();
  window.addEventListener('resize',mark);

  btnTop.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'})});
  btnToc.addEventListener('click',function(e){
    e.stopPropagation();
    var opening=!jump.classList.contains('open');
    jump.classList.toggle('open',opening);
    if(opening){
      mark();
      var c=panel.querySelector('a.cur');
      if(c&&c.scrollIntoView) c.scrollIntoView({block:'nearest'});
    }
  });
  document.addEventListener('click',function(e){
    if(jump.classList.contains('open')&&!jump.contains(e.target)) jump.classList.remove('open');
  });
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape') jump.classList.remove('open');
  });
  panel.addEventListener('click',function(e){
    if(e.target.closest('a')) jump.classList.remove('open');
  });

  window.addEventListener('beforeprint',function(){
    document.querySelectorAll('details').forEach(function(d){d.open=true});
  });
  document.addEventListener('click',function(e){
    var a=e.target.closest('a[href^="#"]');
    if(!a)return;
    var el=document.getElementById(a.getAttribute('href').slice(1));
    if(el){e.preventDefault();el.scrollIntoView({behavior:'smooth',block:'start'});}
  });
})();

/* —— 答题卡：选择、理由、进度、导出 —— */
(function(){
  var body=document.body, total=+(body.getAttribute('data-q')||0),
      book=body.getAttribute('data-book')||document.title;
  var KEY='camp:'+book, store={};
  try{store=JSON.parse(localStorage.getItem(KEY)||'{}')||{}}catch(e){store={}}

  var chs=[].slice.call(document.querySelectorAll('.chapter'));
  if(!chs.length) return;

  function save(){try{localStorage.setItem(KEY,JSON.stringify(store))}catch(e){}}

  chs.forEach(function(ch){
    var box=ch.querySelector('.opts'), zone=ch.querySelector('.zone');
    if(!box||!zone) return;
    var q=box.getAttribute('data-q'), ans=box.getAttribute('data-ans')||'';
    ch.__q=q; ch.__ans=ans;
    var rec=store[q]||{};
    var btns=[].slice.call(box.querySelectorAll('button.opt'));
    var det=ch.querySelector('details.ans');

    if(rec.k){btns.forEach(function(b){b.classList.toggle('on',b.getAttribute('data-k')===rec.k)})}
    var ta=zone.querySelector('.why');
    if(rec.why){ta.value=rec.why}

    function update(){
      var s=zone.querySelector('.st'), txt='还没选', cls='', open=det&&det.open;
      if(rec.k){
        if(!ans){txt='已选 '+rec.k}
        else if(!open){txt='已选 '+rec.k+' · 打开答案核对'}
        else if(rec.k===ans){txt='已选 '+rec.k+' · 与答案一致';cls='ok'}
        else{txt='已选 '+rec.k+' · 与答案不同（答案 '+ans+'）';cls='no'}
      }
      s.textContent=txt; s.className='st '+cls;
      btns.forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-k')===rec.k?'true':'false')});
    }
    update();
    if(det){ det.addEventListener('toggle',function(){update();});
             var sm=det.querySelector('summary');
             if(sm) sm.addEventListener('click',function(){setTimeout(update,0)}); }

    box.addEventListener('click',function(e){
      var b=e.target.closest('button.opt'); if(!b) return;
      btns.forEach(function(x){x.classList.toggle('on',x===b)});
      rec.k=b.getAttribute('data-k'); store[q]=rec; save(); update(); paint();
    });
    ta.addEventListener('input',function(){rec.why=ta.value; store[q]=rec; save();});
  });

  var prog=document.getElementById('prog');
  function paint(){
    var n=0;
    chs.forEach(function(c){ if(c.__q&&store[c.__q]&&store[c.__q].k) n++; });
    if(prog) prog.textContent='已答 '+n+' / '+total;
  }
  paint();

  function pad(s){return s<10?'0'+s:''+s}
  function build(){
    var d=new Date(), out=[], json={book:book,at:d.toISOString(),total:total,answers:[]};
    out.push('【'+book+'】答题记录');
    out.push('时间 '+d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes()));
    out.push('');
    chs.forEach(function(c){
      if(!c.__q) return;
      var r=store[c.__q]||{}, h=c.querySelector('h2'), t=h?h.textContent.replace(/\s+/g,' ').trim():'';
      var mark='未答';
      if(r.k){ mark = c.__ans ? (r.k===c.__ans?'对':'错，应为'+c.__ans) : '未比对' }
      out.push(c.__q+'　'+t);
      out.push('　选 '+(r.k||'—')+'　'+mark);
      if(r.why&&r.why.replace(/\s+/g,'')) out.push('　理由 '+r.why.replace(/\s+/g,' ').trim());
      json.answers.push({q:c.__q,title:t,pick:r.k||'',key:c.__ans||'',
        hit:(r.k&&c.__ans)?(r.k===c.__ans):null, why:(r.why||'').trim()});
    });
    out.push('');
    out.push('以下是机器可读数据：');
    out.push(JSON.stringify(json));
    return out.join('\n');
  }
  window.campExport=build;

  var modal=document.getElementById('exModal'), tx=document.getElementById('exText');
  function open(){ if(!modal) return; tx.value=build(); modal.classList.add('on'); document.body.classList.add('exporting'); tx.focus(); tx.setSelectionRange(0,0); tx.scrollTop=0; }
  function close(){ if(modal) modal.classList.remove('on'); document.body.classList.remove('exporting') }

  var be=document.getElementById('btnExport');
  if(be) be.addEventListener('click',open);
  if(modal){
    modal.addEventListener('click',function(e){ if(e.target===modal) close(); });
    document.getElementById('exClose').addEventListener('click',close);
    document.getElementById('exCopy').addEventListener('click',function(){
      tx.select();
      var ok=false;
      try{ ok=document.execCommand('copy') }catch(e){}
      if(navigator.clipboard&&navigator.clipboard.writeText){ navigator.clipboard.writeText(tx.value).catch(function(){}) }
      this.textContent = ok ? '已复制' : '已选中，按 Ctrl+C';
      var b=this; setTimeout(function(){b.textContent='复制'},1600);
    });
    document.getElementById('exDl').addEventListener('click',function(){
      var blob=new Blob([tx.value],{type:'text/plain;charset=utf-8'});
      var a=document.createElement('a');
      a.href=URL.createObjectURL(blob);
      a.download=book+'·答题记录.txt';
      document.body.appendChild(a); a.click(); a.remove();
    });
  }
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape'&&modal&&modal.classList.contains('on')) close();
  });
})();
