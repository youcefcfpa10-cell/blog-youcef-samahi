
"use strict";

/*
 * مصادقة مدونة سماحي يوسف
 * صفحة دخول المدير فقط.
 * التسجيل غير متاح من واجهة الموقع.
 * التحقق من صلاحية المدير يتم على الخادم.
 */

(() => {
    const $ = (id) => document.getElementById(id);

    const loginForm = $("loginForm");
    const loginNotice = $("loginNotice");

    if (!loginForm || !loginNotice) {
        console.error("عناصر تسجيل الدخول غير مكتملة.");
        return;
    }

    let csrfToken = null;

    function showNotice(message, type = "error") {
        loginNotice.textContent = message;
        loginNotice.dataset.type = type;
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
                "الخادم لم يُرجع استجابة صحيحة. تحقق من اتصال المدونة."
            );
        }

        if (!response.ok) {
            throw new Error(
                data.error || `حدث خطأ في الخادم (${response.status}).`
            );
        }

        return data;
    }

    async function refreshCsrf() {
        const data = await requestJSON("/api/csrf");

        if (!data.token) {
            throw new Error("تعذر الحصول على رمز الحماية.");
        }

        csrfToken = data.token;
        return csrfToken;
    }

    loginForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        const button = loginForm.querySelector(
            'button[type="submit"]'
        );

        const originalText = button.textContent;

        button.disabled = true;
        button.textContent = "جارٍ التحقق...";

        showNotice("جارٍ التحقق من بيانات الدخول...", "info");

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

            showNotice("تم تسجيل الدخول بنجاح.", "success");

            window.location.assign(
                data.redirect || "/admin-dashboard.html"
            );

        } catch (error) {
            showNotice(error.message);

            const passwordInput = loginForm.querySelector(
                '[name="password"]'
            );

            if (passwordInput) {
                passwordInput.value = "";
            }

            console.error("Login error:", error);

            // إذا انتهت صلاحية رمز الحماية نحاول تجديده.
            try {
                await refreshCsrf();
            } catch (csrfError) {
                console.warn("CSRF refresh error:", csrfError);
            }

        } finally {
            button.disabled = false;
            button.textContent = originalText;
        }
    });

    async function initialize() {
        try {
            await refreshCsrf();
        } catch (error) {
            showNotice(
                "تعذر الاتصال بخدمة الحماية. حدّث الصفحة وحاول مجدداً."
            );

            console.error("CSRF initialization error:", error);
        }
    }

    initialize();

})();
