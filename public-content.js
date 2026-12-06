
(() => {
    const map = {
        article: {
            url: '/api/content?kind=article',
            grid: 'articlesGrid',
            cls: 'article-card'
        },
        lesson: {
            url: '/api/content?kind=lesson',
            grid: 'lessonsGrid',
            cls: 'lesson-card'
        },
        course: {
            url: '/api/content?kind=course',
            grid: 'coursesGrid',
            cls: 'course-card'
        },
        file: {
            url: '/api/content?kind=file',
            grid: 'filesGrid',
            cls: 'file-card'
        },
        video: {
            url: '/api/content?kind=video',
            grid: 'videosContainer',
            cls: 'video-card'
        }
    };

    const esc = value =>
        String(value || '').replace(/[&<>"']/g, c => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        }[c]));

    function getExtension(item) {
        if (item.extension || item.file_extension) {
            return String(
                item.extension || item.file_extension
            ).replace(/^\./, '').toLowerCase();
        }

        const filename =
            item.original_filename ||
            item.filename ||
            item.title ||
            '';

        const match = String(filename).match(/\.([a-z0-9]+)$/i);

        if (match) return match[1].toLowerCase();

        const attachment = item.attachment || item.url || '';

        try {
            const pathname = new URL(
                attachment,
                window.location.origin
            ).pathname;

            const urlMatch = pathname.match(/\.([a-z0-9]+)$/i);

            return urlMatch ? urlMatch[1].toLowerCase() : '';
        } catch {
            return '';
        }
    }

    function normalizeFile(item) {
        const attachment = item.attachment || item.url || '';

        return {
            ...item,
            title: item.attachment_name || item.title || item.name || 'وثيقة تعليمية',
            name: item.attachment_name || item.title || item.name || 'وثيقة تعليمية',
            url: attachment,
            attachment: attachment,
            extension: getExtension(item),
            description: item.attachment_description || item.summary || item.description || '',
            category: item.category || 'عام',
            level: item.level || '',
            created_at: item.created_at || '',
            date: item.created_at || item.date || '',
            size: item.size || ''
        };
    }

    async function loadContent(kind, cfg) {
        const grid = document.getElementById(cfg.grid);

        if (!grid) return;

        try {
            // صفحة المقالات تعتمد حصراً على المقالات المنشورة في قاعدة البيانات.
            if (kind === 'article' || kind === 'lesson') grid.replaceChildren();

            const response = await fetch(cfg.url);

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const data = await response.json();

            const items = Array.isArray(data.items)
                ? data.items
                : [];

            // المكتبة: جلب البيانات فقط، دون إنشاء بطاقات هنا.
            if (kind === 'file') {
                window.FILES_DATA = items.map(normalizeFile);

                document.dispatchEvent(
                    new CustomEvent('files:data-loaded', {
                        detail: window.FILES_DATA
                    })
                );

                return;
            }

            // بقية أقسام المدونة تحتفظ بطريقة العرض الحالية.
            items.forEach(x => {
                const col = document.createElement('div');

                col.className =
                    kind === 'article' || kind === 'lesson'
                        ? ''
                        : 'col-md-6 col-lg-4';

                const cover = x.cover
                    ? `<img src="${esc(x.cover)}" alt=""
                        style="width:100%;height:170px;object-fit:cover;border-radius:12px">`
                    : '';

                const link = kind === 'article' ? `article-single.html?id=${encodeURIComponent(x.id)}` : `content.html?id=${encodeURIComponent(x.id)}`;

                col.innerHTML =
                    kind === 'article'
                        ? `<article class="article-card">
                            <div class="article-cover">${cover || '✦'}</div>
                            <div class="article-body">
                                <span class="article-category">${esc(x.category)}</span>
                                <h3>${esc(x.title)}</h3>
                                <p class="article-description">${esc(x.summary)}</p>
                                <a href="${link}">اقرأ المقال</a>
                            </div>
                        </article>`

                    : kind === 'lesson'
                        ? `<article class="lesson-card">
                            <div class="lesson-cover">${cover || '📘'}</div>
                            <div class="lesson-body">
                                <span class="lesson-category">${esc(x.specialty || x.category)}</span>
                                <h3>${esc(x.title)}</h3>
                                <p class="lesson-description">${esc(x.summary)}</p>
                                <div class="lesson-details">
                                  <span class="detail-item">${esc(x.level || '')}</span>
                                  <span class="detail-item">${esc(x.duration || '')}</span>
                                </div>
                                <a class="lesson-link" href="${link}">عرض الدرس</a>
                            </div>
                        </article>`

                    : kind === 'course'
                        ? `<div class="course-card h-100">
                            <div class="p-3">
                                ${cover}
                                <h3>${esc(x.title)}</h3>
                                <p>${esc(x.summary)}</p>
                                <p>${esc(x.specialty || x.category)}
                                ${esc(x.level)} ${esc(x.duration)}</p>
                                <a href="${link}">تفاصيل الدورة</a>
                            </div>
                        </div>`

                    : `<div class="video-card h-100 p-3">
                        ${cover}
                        <h3>${esc(x.title)}</h3>
                        <p>${esc(x.summary)}</p>
                        ${x.video_url
                            ? `<a href="${esc(x.video_url)}" target="_blank" rel="noopener">مشاهدة الفيديو</a>`
                            : `<a href="${link}">التفاصيل</a>`}
                    </div>`;

                const card = col.firstElementChild || col;

                if (kind === 'article') {
                    const dateValue = x.created_at || x.updated_at || '';
                    card.dataset.title = x.title || '';
                    card.dataset.category = x.category || '';
                    card.dataset.description = x.summary || '';
                    card.dataset.date = dateValue ? String(dateValue).slice(0, 10) : '';
                }

                if (kind === 'lesson') {
                    const dateValue = x.created_at || x.updated_at || '';
                    card.dataset.title = x.title || '';
                    card.dataset.specialty = x.specialty || x.category || '';
                    card.dataset.level = x.level || '';
                    card.dataset.description = x.summary || '';
                    card.dataset.date = dateValue ? String(dateValue).slice(0, 10) : '';
                }

                grid.appendChild(card);
            });

            document.dispatchEvent(
                new CustomEvent('public-content:loaded', { detail: kind })
            );

        } catch (error) {
            console.warn(
                `تعذر تحميل محتوى ${kind}:`,
                error
            );

            if (kind === 'file') {
                window.FILES_DATA = [];

                document.dispatchEvent(
                    new CustomEvent('files:data-loaded', {
                        detail: []
                    })
                );
            }
        }
    }


// ======================================
// تحميل الفيديوهات من قاعدة البيانات
// ======================================

async function loadVideosFromDatabase() {

    if (!document.getElementById("videosContainer")) return;

    try {

        const response = await fetch(
            "/api/content?kind=video",
            { cache: "no-store" }
        );

        if (!response.ok) {
            throw new Error("HTTP " + response.status);
        }

        const data = await response.json();

        const items = Array.isArray(data.items)
            ? data.items
            : [];

        const videos = items.map(item => ({
            id: item.id,
            title: item.title || "",
            category: item.category || "عام",
            description: item.summary || "",
            duration: item.duration || "",
            videoUrl: item.video_url || "",
            image: item.cover || "",
            date: item.created_at
                ? String(item.created_at).slice(0, 10)
                : "",
            created_at: item.created_at || "",
            resources: []
        }));

        // الأحدث أولاً
        videos.sort((a, b) => {
            const dateA = Date.parse(a.created_at) || 0;
            const dateB = Date.parse(b.created_at) || 0;
            return dateB - dateA;
        });

        document.dispatchEvent(
            new CustomEvent("videos:data-loaded", {
                detail: videos
            })
        );

        console.log("تم تحميل الفيديوهات:", videos.length);

    } catch (error) {

        console.warn("تعذر تحميل الفيديوهات:", error);

        document.dispatchEvent(
            new CustomEvent("videos:data-loaded", {
                detail: []
            })
        );
    }
}

loadVideosFromDatabase();

    Object.entries(map).forEach(([kind, cfg]) => {
        loadContent(kind, cfg);
    });

})();
