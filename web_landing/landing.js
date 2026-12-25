(function () {
  'use strict';

  var config = window.MAYOS_LANDING || {};
  var securePrefix = 'FlutterSecureStorage.';
  var languageKey = 'mayos.display_language';
  var firstTouchKey = 'mayos.first_touch';
  var analyticsQueue = [];
  var analyticsReady = false;

  function captureFirstTouch() {
    try {
      if (localStorage.getItem(firstTouchKey) !== null) return;
      var params = new URLSearchParams(location.search);
      var touch = {};
      ['utm_source', 'utm_medium', 'utm_campaign'].forEach(function (key) {
        if (params.has(key)) touch[key] = params.get(key);
      });
      var referrer = document.referrer ? new URL(document.referrer) : null;
      if (referrer && referrer.hostname && referrer.hostname.toLowerCase() !== location.hostname.toLowerCase()) {
        touch.referrer_host = referrer.hostname.toLowerCase();
      }
      if (Object.keys(touch).length) localStorage.setItem(firstTouchKey, JSON.stringify(touch));
    } catch (_error) { /* Storage and malformed referrers are best effort. */ }
  }

  function skipSignedIn() {
    // The account-deletion and terms pages must stay reachable for signed-in
    // visitors too: someone may need the public form for another device or
    // account, or want to read the terms they accepted.
    var page = document.body && document.body.dataset.page;
    if (page === 'account-deletion' || page === 'terms') {
      return false;
    }
    try {
      if (Object.prototype.hasOwnProperty.call(localStorage, securePrefix + 'mayos.access_token')) {
        location.replace('/app/');
        return true;
      }
    } catch (_error) { /* A blocked storage API leaves the public page usable. */ }
    return false;
  }

  function selectedLanguage() {
    try {
      var storedLanguage = localStorage.getItem(languageKey);
      if (storedLanguage === 'ar' || storedLanguage === 'en') return storedLanguage;
    } catch (_error) { /* Continue with browser preference. */ }
    var browser = (navigator.languages && navigator.languages[0]) || navigator.language || '';
    if (/^en/i.test(browser)) return 'en';
    if (/^ar/i.test(browser)) return 'ar';
    return 'ar';
  }

  function updatePageMetadata(language) {
    // Both the landing and the account-deletion page carry their EN/AR title
    // and description as data-copy slots, so one function serves both pages.
    var titleSlot = document.querySelector('title[data-copy="page_title"]');
    if (titleSlot) {
      var title = titleSlot.getAttribute('data-' + language);
      if (title) document.title = title;
    }
    var descriptionSlot = document.querySelector('meta[data-copy="page_description"]');
    if (descriptionSlot) {
      var meta = document.querySelector('meta[name="description"]');
      var description = descriptionSlot.getAttribute('data-' + language);
      if (meta && description) meta.content = description;
    }
  }

  function updateCopy(language) {
    document.querySelectorAll('[data-copy]').forEach(function (element) {
      var copyText = element.getAttribute('data-' + language);
      if (copyText !== null) {
        if (element.dataset.rich === 'true') element.innerHTML = copyText;
        else if (element.querySelector('svg')) {
          Array.prototype.slice.call(element.childNodes).forEach(function (child) {
            if (child.nodeType === Node.TEXT_NODE) child.remove();
          });
          element.appendChild(document.createTextNode(copyText));
        } else element.textContent = copyText;
      }
    });
    document.querySelectorAll('[data-alt-' + language + ']').forEach(function (image) {
      image.alt = image.getAttribute('data-alt-' + language);
    });
    document.querySelectorAll('[data-label-' + language + ']').forEach(function (element) {
      element.setAttribute('aria-label', element.getAttribute('data-label-' + language));
    });
  }

  function userAgent() {
    return (typeof navigator !== 'undefined' && navigator.userAgent) || '';
  }

  function isIos() {
    var agent = userAgent();
    // iPadOS in desktop mode reports a Mac user agent; touch points give it away.
    var iPadDesktop = /Macintosh/.test(agent) && navigator.maxTouchPoints > 1;
    return /\b(iPhone|iPad|iPod)\b/.test(agent) || iPadDesktop;
  }

  // Social apps' embedded browsers cannot add a page to the home screen
  // (the app's in_app_browser_detection.dart list, plus Gmail).
  function isInAppBrowser() {
    return /tiktok|musical_ly|trill_|bytedancewebview|instagram|whatsapp|line\/|snapchat|gsa\/|twitter|fb_iab|fbav|fban|facebook|\bgmail\b/i.test(userAgent());
  }

  // iPhone Safari keeps Share under ☰ (iOS 27), under ⋯ (iOS 26) or in the
  // bottom bar (older). Its OS number is frozen at 18, so read Version/.
  function safariShare() {
    var match = /\b(?:iPhone|iPod)\b.*\bVersion\/(\d+)/.exec(userAgent());
    var version = match ? Number(match[1]) : 27;
    return version >= 27 ? 'menu' : version === 26 ? 'more' : 'bar';
  }

  function markPlatform() {
    var root = document.documentElement;
    if (isIos()) {
      root.dataset.platform = 'ios';
      // Safari keeps Share in the bottom bar; Chrome, Edge, Firefox and the
      // other iOS browsers put it next to the address at the top.
      if (isInAppBrowser()) root.dataset.browser = 'in-app';
      else if (/CriOS|EdgiOS|FxiOS|OPiOS|OPT\/|DuckDuckGo|Ddg\/|YaBrowser/.test(userAgent())) root.dataset.browser = 'top-bar';
      else {
        root.dataset.browser = 'safari';
        root.dataset.safari = safariShare();
      }
    } else if (/Android/i.test(userAgent())) {
      root.dataset.platform = 'android';
    }
  }

  function launchedFromHomeScreen() {
    try {
      return navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
    } catch (_error) {
      return false;
    }
  }

  // #1043: the home-screen app has its own storage, so the visit's opaque
  // PostHog id rides in the address it is saved from.
  var handoffIdPattern = /^[A-Za-z0-9-]{8,64}$/;

  function tagInstallLink() {
    try {
      var ph = window.posthog;
      var id = analyticsReady && ph && ph.get_distinct_id && ph.get_distinct_id();
      if (typeof id !== 'string' || !handoffIdPattern.test(id)) return;
      var url = new URL(location.href);
      url.searchParams.set('ph', id);
      history.replaceState(history.state, '', url.pathname + url.search + url.hash);
    } catch (_e) { /* the funnel just does not join */ }
  }

  function signUpLocation() {
    var id = new URLSearchParams(location.search).get('ph');
    return '/app/register' + (id && handoffIdPattern.test(id) ? '?ph=' + encodeURIComponent(id) : '');
  }

  function installSheet() {
    return document.getElementById('install-sheet');
  }

  function openInstallSheet() {
    var root = document.documentElement;
    if (root.dataset.platform === 'ios' && root.dataset.browser !== 'in-app') tagInstallLink();
    var sheet = installSheet();
    if (typeof sheet.showModal === 'function') sheet.showModal();
    else sheet.setAttribute('open', '');
  }

  function closeInstallSheet() {
    var sheet = installSheet();
    if (typeof sheet.close === 'function') sheet.close();
    else sheet.removeAttribute('open');
  }

  function copyLink(button) {
    var url = button.getAttribute('data-copy-url');
    var copied = function () {
      button.textContent = button.getAttribute('data-done-' + document.documentElement.lang);
    };
    // Without clipboard access, show the address so it can be selected by hand.
    var showAddress = function () { button.textContent = url; };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(copied, showAddress);
    } else {
      showAddress();
    }
  }

  function handleInstallClick(event) {
    if (event.target.closest('[data-ios-install]')) openInstallSheet();
    else if (event.target.closest('[data-close-install]')) closeInstallSheet();
    else if (event.target.closest('[data-copy-url]')) copyLink(event.target.closest('[data-copy-url]'));
    // A tap on the dimmed backdrop lands on the dialog element itself.
    else if (event.target === installSheet()) closeInstallSheet();
  }

  function updateLanguageToggle(language) {
    var toggle = document.getElementById('language-toggle');
    toggle.textContent = language === 'ar' ? 'English' : 'العربية';
    toggle.setAttribute('aria-label', language === 'ar' ? 'Change language to English' : 'تغيير اللغة إلى العربية');
  }

  function setLanguage(language) {
    document.documentElement.lang = language;
    document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr';
    document.querySelector('nav').setAttribute('aria-label', language === 'ar' ? 'التنقل الرئيسي' : 'Main navigation');
    updatePageMetadata(language);
    updateCopy(language);
    updateLanguageToggle(language);
    try { localStorage.setItem(languageKey, language); } catch (_error) { /* Choice remains active until navigation. */ }
  }

  function loadAnalytics() {
    if (!config.posthogKey) return;
    var script = document.createElement('script');
    script.src = '/app/posthog_init.js';
    script.async = true;
    script.onload = function () {
      window.mayosInitializePosthog(config.posthogKey, '{}').then(function () {
        analyticsReady = true;
        flushAnalyticsQueue();
      }).catch(function (error) {
        console.error('MAYOS analytics could not initialize.', error);
      });
    };
    document.head.appendChild(script);
  }

  function flushAnalyticsQueue() {
    if (!analyticsReady || !window.mayosCapturePosthog) return;
    while (analyticsQueue.length) {
      var queuedEvent = analyticsQueue[0];
      try {
        window.mayosCapturePosthog(queuedEvent.event, JSON.stringify(queuedEvent.properties));
        analyticsQueue.shift();
      } catch (error) {
        console.error('MAYOS analytics event remains queued after capture failed.', error);
        return;
      }
    }
  }

  function track(event, properties) {
    if (!config.posthogKey) return;
    analyticsQueue.push({event: event, properties: properties || {}});
    flushAnalyticsQueue();
  }

  if (skipSignedIn()) return;
  // The landing page added to the home screen opens as the app: someone with
  // no saved session goes straight to sign-up inside it (#1028).
  if (!document.body.dataset.page && launchedFromHomeScreen()) {
    location.replace(signUpLocation());
    return;
  }
  captureFirstTouch();
  markPlatform();
  var language = selectedLanguage();
  setLanguage(language);
  document.getElementById('language-toggle').addEventListener('click', function () {
    language = language === 'ar' ? 'en' : 'ar';
    setLanguage(language);
  });
  document.addEventListener('click', function (event) {
    var target = event.target.closest('[data-track]');
    if (target) track(target.dataset.track, {});
    handleInstallClick(event);
  });
  requestAnimationFrame(function () {
    requestAnimationFrame(loadAnalytics);
  });
}());
