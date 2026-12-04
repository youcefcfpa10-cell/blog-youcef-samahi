"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const loginForm = $("loginForm"), recoveryForm = $("recoveryForm");
  const notice = $("loginNotice"), recoveryNotice = $("recoveryNotice");
  const toggle = $("modeToggle"), recoveryToggle = $("recoveryToggle");
  let csrfToken = null, registrationOpen = false, registerMode = false;
  const show = (el, msg, type="error") => { el.textContent=msg; el.dataset.type=type; };
  async function api(url, options={}) {
    const r=await fetch(url,{credentials:"same-origin",cache:"no-store",...options,headers:{Accept:"application/json",...(options.headers||{})}});
    let d={}; try { d=await r.json(); } catch (_) { throw new Error("تعذر فهم استجابة الخادم."); }
    if(!r.ok) throw new Error(d.error || `خطأ في الخادم (${r.status}).`);
    return d;
  }
  async function refreshCsrf(){ const d=await api('/api/csrf'); if(!d.token) throw new Error('تعذر تهيئة الحماية.'); csrfToken=d.token; }
  function setMode(isRegister){
    registerMode=!!isRegister;
    $('registerFields').hidden=!registerMode;
    $('adminName').required=registerMode;
    $('authTitle').textContent=registerMode?'إنشاء حساب المدير الأول':'تسجيل الدخول';
    $('authSubtitle').textContent=registerMode?'أنشئ حساب المدير الأول للمدونة':'مرحباً بعودتك إلى لوحة إدارة المدونة';
    $('authSubmit').textContent=registerMode?'إنشاء الحساب والدخول':'دخول إلى لوحة التحكم';
    $('loginPassword').autocomplete=registerMode?'new-password':'current-password';
    toggle.textContent=registerMode?'العودة إلى تسجيل الدخول':'إنشاء حساب المدير الأول';
    show(notice,'','info');
  }
  toggle.addEventListener('click',()=>setMode(!registerMode));
  recoveryToggle.addEventListener('click',()=>{ recoveryForm.hidden=!recoveryForm.hidden; loginForm.hidden=!recoveryForm.hidden; recoveryToggle.textContent=recoveryForm.hidden?'إعادة تهيئة بيانات المدير':'العودة إلى تسجيل الدخول'; });
  loginForm.addEventListener('submit',async e=>{
    e.preventDefault(); const btn=$('authSubmit'), old=btn.textContent; btn.disabled=true; btn.textContent='جارٍ المعالجة...';
    try {
      if(!csrfToken) await refreshCsrf();
      const fd=new FormData(loginForm), payload={email:String(fd.get('email')||'').trim(),password:fd.get('password')};
      let d;
      if(registerMode){ payload.name=String(fd.get('name')||'').trim(); d=await api('/api/auth/register',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken},body:JSON.stringify(payload)}); }
      else { d=await api('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken},body:JSON.stringify(payload)}); }
      show(notice,registerMode?'تم إنشاء الحساب بنجاح.':'تم تسجيل الدخول بنجاح.','success');
      location.assign(d.redirect||'/admin-dashboard.html');
    } catch(err){ show(notice,err.message); console.error('Authentication error:',err); try{await refreshCsrf();}catch(_){} }
    finally{btn.disabled=false;btn.textContent=old;}
  });
  recoveryForm.addEventListener('submit',async e=>{
    e.preventDefault(); const btn=recoveryForm.querySelector('button[type="submit"]'); btn.disabled=true;
    try{
      if(!csrfToken) await refreshCsrf();
      const d=await api('/api/auth/recover',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken},body:JSON.stringify({name:$('recoveryName').value.trim(),email:$('recoveryEmail').value.trim(),token:$('recoveryToken').value,password:$('newPassword').value})});
      // إعادة إنشاء CSRF token لأن الخادم يمسح الجلسة بعد تغيير بيانات المدير.
      csrfToken=null; await refreshCsrf();
      show(recoveryNotice,d.message||'تم حفظ بيانات المدير الجديدة. يمكنك تسجيل الدخول الآن.','success');
      recoveryForm.reset();
    }catch(err){show(recoveryNotice,err.message);}
    finally{btn.disabled=false;}
  });
  async function init(){
    try{
      await refreshCsrf();
      const status=await api('/api/setup/status'); registrationOpen=!!status.registration_open;
      toggle.hidden=!registrationOpen;
      if(registrationOpen) setMode(true); else setMode(false);
    }catch(err){show(notice,'تعذر الاتصال بالخادم أو بقاعدة البيانات. حدّث الصفحة، وإذا استمر الخطأ راجع سجل Render.');console.error(err);}
  }
  init();
})();
