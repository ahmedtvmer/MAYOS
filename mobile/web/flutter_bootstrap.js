{{flutter_js}}
{{flutter_build_config}}

window.addEventListener('flutter-first-frame', () => {
  const loadingScreen = document.getElementById('mayos-loading');
  if (loadingScreen === null) return;

  const removeLoadingScreen = () => {
    loadingScreen.removeEventListener('transitionend', onTransitionEnd);
    loadingScreen.remove();
  };
  const onTransitionEnd = (event) => {
    if (event.target === loadingScreen && event.propertyName === 'opacity') {
      removeLoadingScreen();
    }
  };
  const toMilliseconds = (value) => {
    const number = Number.parseFloat(value);
    return value.trim().endsWith('ms') ? number : number * 1000;
  };
  const style = window.getComputedStyle(loadingScreen);
  const duration = Math.max(
    ...style.transitionDuration.split(',').map(toMilliseconds),
  );
  const delay = Math.max(...style.transitionDelay.split(',').map(toMilliseconds));

  loadingScreen.addEventListener('transitionend', onTransitionEnd);
  loadingScreen.classList.add('is-hidden');
  window.setTimeout(removeLoadingScreen, duration + delay + 50);
}, { once: true });

// Startup failure (#439): replace the splash with a message and a Reload button
// instead of leaving it up forever. A first frame that still arrives later
// removes the whole loading screen, message included.
const mayosStartup = (() => {
  // After the engine is ready, the first frame normally follows within a few seconds.
  const FIRST_FRAME_TIMEOUT_MS = 20000;
  // Whole startup, downloads included, for very slow connections.
  const STARTUP_TIMEOUT_MS = 90000;
  let started = false;
  let failed = false;
  const timers = [];

  const fail = (reason, error) => {
    if (started || failed) return;
    failed = true;
    timers.forEach((timer) => window.clearTimeout(timer));
    console.error('MAYOS web startup failed:', reason, error);
    try {
      if (window.posthog && typeof window.posthog.capture === 'function') {
        window.posthog.capture('web_startup_failed', { reason });
      }
    } catch (_) {
      // Analytics must never block the error screen.
    }
    const loadingScreen = document.getElementById('mayos-loading');
    const panel = document.getElementById('mayos-startup-error');
    if (loadingScreen === null || panel === null) return;
    loadingScreen.classList.add('has-error');
    loadingScreen.removeAttribute('aria-hidden');
    panel.hidden = false;
    const reload = document.getElementById('mayos-startup-reload');
    if (reload !== null) {
      reload.addEventListener('click', () => window.location.reload());
      reload.focus();
    }
  };

  const watch = (milliseconds, reason) => {
    timers.push(window.setTimeout(() => fail(reason), milliseconds));
  };

  window.addEventListener('flutter-first-frame', () => {
    started = true;
    timers.forEach((timer) => window.clearTimeout(timer));
  }, { once: true });

  // The Flutter loader never settles when one of its scripts (main.dart.js)
  // fails to load, so catch load errors of this site's own scripts directly.
  // Scripts from other origins (PostHog, Google) may be blocked and are ignored.
  window.addEventListener('error', (event) => {
    const script = event.target;
    if (!(script instanceof HTMLScriptElement) || !script.src) return;
    if (new URL(script.src, window.location.href).origin !== window.location.origin) return;
    fail('script_failed', new Error(`Could not load ${script.src}`));
  }, true);

  watch(STARTUP_TIMEOUT_MS, 'startup_timeout');
  return { fail, watch, FIRST_FRAME_TIMEOUT_MS };
})();

try {
  Promise.resolve(_flutter.loader.load({
    onEntrypointLoaded: async (engineInitializer) => {
      try {
        // Emoji come from this site: the CSP blocks Flutter's default, Google Fonts.
        const appRunner = await engineInitializer.initializeEngine({
          fontFallbackBaseUrl: new URL('fallback-fonts/', document.baseURI).href,
        });
        mayosStartup.watch(mayosStartup.FIRST_FRAME_TIMEOUT_MS, 'no_first_frame');
        await appRunner.runApp();
      } catch (error) {
        mayosStartup.fail('engine_failed', error);
      }
    },
  })).catch((error) => mayosStartup.fail('loader_failed', error));
} catch (error) {
  mayosStartup.fail('loader_failed', error);
}
