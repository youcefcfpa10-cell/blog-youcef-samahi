"use strict";

/*
 * مصادقة مدونة سماحي يوسف
 * لا يعتمد إظهار نموذج التسجيل على نجاح طلب الشبكة.
 * القرار النهائي بفتح التسجيل أو إغلاقه يتخذه الخادم.
 */

(() => {
    const $ = (id) => document.getElementById(id);

    const authContainer = $("authContainer");
    const loginForm = $("loginForm");
    const registerForm = $("registerForm");
    const loginNotice = $("loginNotice");
    const registerNotice = $("registerNotice");
    const showRegisterButton = $("showRegister");
    const showLoginButton = $("showLogin");

    if (
        !authContainer || !loginForm || !registerForm ||
        !showRegisterButton || !showLoginButton
    ) {
        console.error("عناصر صفحة تسجيل الإدارة غير مكتملة.");
        return;
    }

    let csrfToken = null;
    // null تعني أن حالة التسجيل لم تُعرف بعد أو تعذر الاتصال بالخادم.
    let registrationOpen = null;

    function showNotice(element, message, type = "error") {
        if (!element) return;
        element.textContent = message;
        element.dataset.type = type;
    }

    async function requestJSON(url, options = {}) {
        const response = await fetch(url, {
            credentials: "same-origin",
            cache: "no-store",
            ...options,
            headers: {
                Accept: "application/json",
                ...(options.headers || {})
            }
        });

        let data = {};
        try {
            data = await response.json();
        } catch (_) {
            throw new Error(
                "الخادم لم يُرجع استجابة صحيحة. تأكد من تشغيل المدونة من خلال Flask."
            );
        }

        if (!response.ok) {
            throw new Error(data.error || `حدث خطأ في الخادم (${response.status}).`);
        }

        return data;
    }

    async function refreshCsrf() {
        const data = await requestJSON("/api/csrf");
        if (!data.token) {
            throw new Error("لم يتمكن الخادم من إصدار رمز الحماية.");
        }
        csrfToken = data.token;
        return csrfToken;
    }

    async function refreshRegistrationStatus() {
        const data = await requestJSON("/api/setup/status");
        registrationOpen = data.registration_open === true;

        if (registrationOpen) {
            showRegisterButton.disabled = false;
            showRegisterButton.textContent = "إنشاء حساب المدير";
            showNotice(
                registerNotice,
                "يمكنك إنشاء حساب المدير الأول.",
                "success"
            );
        } else {
            showRegisterButton.disabled = true;
            showRegisterButton.textContent = "التسجيل مغلق";
            showNotice(
                registerNotice,
                "يوجد حساب مدير مسجل بالفعل. استخدم نموذج تسجيل الدخول."
            );
        }

        return registrationOpen;
    }

    // إظهار النموذج فوراً، ثم التحقق من حالة التسجيل في الخلفية.
    showRegisterButton.addEventListener("click", async () => {
        if (showRegisterButton.disabled) return;

        authContainer.classList.add("active");
        showNotice(
            registerNotice,
            "جارٍ التحقق من إمكانية إنشاء حساب المدير...",
            "info"
        );

        try {
            const isOpen = await refreshRegistrationStatus();

            if (!isOpen) {
                authContainer.classList.remove("active");
                showNotice(
                    registerNotice,
                    "تم إنشاء حساب المدير مسبقاً. التسجيل مغلق؛ استخدم نموذج الدخول."
                );
                return;
            }

            // لا نحتاج إلى انتظار CSRF لإظهار النموذج.
            try {
                await refreshCsrf();
            } catch (error) {
                showNotice(
                    registerNotice,
                    "النموذج ظاهر، لكن تعذر الاتصال بخدمة الحماية. تحقق من تشغيل الخادم ثم أعد المحاولة."
                );
            }

        } catch (error) {
            // لا نمنع المستخدم من رؤية النموذج بسبب فشل فحص الحالة.
            registrationOpen = null;
            showRegisterButton.disabled = false;
            showRegisterButton.textContent = "إنشاء حساب المدير";
            showNotice(
                registerNotice,
                "تعذر التحقق من حالة التسجيل. يمكنك المحاولة؛ وسيؤكد الخادم إن كان التسجيل متاحاً."
            );
            console.error("Registration status error:", error);
        }
    });

    showLoginButton.addEventListener("click", () => {
        authContainer.classList.remove("active");
    });

    loginForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        const button = loginForm.querySelector('button[type="submit"]');
        const originalText = button.textContent;
        button.disabled = true;
        button.textContent = "جارٍ التحقق...";
        showNotice(loginNotice, "جارٍ التحقق من بيانات الدخول...", "info");

        try {
            const token = csrfToken || await refreshCsrf();
            const formData = new FormData(loginForm);

            const data = await requestJSON("/api/auth/login", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": token
                },
                body: JSON.stringify({
                    email: formData.get("email"),
                    password: formData.get("password")
                })
            });

            showNotice(loginNotice, "تم تسجيل الدخول بنجاح.", "success");
            window.location.assign(data.redirect || "/admin-dashboard.html");

        } catch (error) {
            showNotice(loginNotice, error.message);
            const password = loginForm.querySelector('[name="password"]');
            if (password) password.value = "";
            console.error("Login error:", error);
        } finally {
            button.disabled = false;
            button.textContent = originalText;
        }
    });

    registerForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        // نمنع الإرسال فقط إذا أكد الخادم صراحة أن التسجيل مغلق.
        if (registrationOpen === false) {
            showNotice(
                registerNotice,
                "التسجيل مغلق لأن حساب المدير موجود بالفعل. استخدم تسجيل الدخول."
            );
            return;
        }

        if (!registerForm.reportValidity()) return;

        const button = registerForm.querySelector('button[type="submit"]');
        const originalText = button.textContent;
        button.disabled = true;
        button.textContent = "جارٍ إنشاء الحساب...";
        showNotice(registerNotice, "جارٍ إنشاء حساب المدير...", "info");

        try {
            const token = csrfToken || await refreshCsrf();
            const formData = new FormData(registerForm);

            const data = await requestJSON("/api/auth/register", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": token
                },
                body: JSON.stringify({
                    name: formData.get("name"),
                    email: formData.get("email"),
                    password: formData.get("password")
                })
            });

            registrationOpen = false;
            showNotice(
                registerNotice,
                "تم إنشاء الحساب بنجاح. جارٍ فتح لوحة التحكم...",
                "success"
            );

            window.location.assign(data.redirect || "/admin-dashboard.html");

        } catch (error) {
            showNotice(registerNotice, error.message);
            console.error("Registration error:", error);
        } finally {
            button.disabled = false;
            button.textContent = originalText;
        }
    });

    async function initialize() {
        // فشل أحد الطلبين لا يعطل الآخر ولا يخفي زر التسجيل.
        try {
            await refreshCsrf();
        } catch (error) {
            console.warn("CSRF initialization:", error);
        }

        try {
            await refreshRegistrationStatus();
        } catch (error) {
            registrationOpen = null;
            showRegisterButton.disabled = false;
            showRegisterButton.textContent = "إنشاء حساب المدير";
            showNotice(
                registerNotice,
                "تعذر الاتصال بالخادم للتحقق من حالة التسجيل. تأكد من تشغيل app.py."
            );
            console.error("Setup initialization:", error);
        }
    }

    initialize();
})();
