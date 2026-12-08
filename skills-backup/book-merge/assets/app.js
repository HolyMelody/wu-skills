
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
