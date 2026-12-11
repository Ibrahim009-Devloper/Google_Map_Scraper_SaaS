/**
 * Builds the static Admin Console's CSS (and copies admin.html + js/admin.js)
 * into frontend/dist/, which is mounted at the site root (/admin.css, /admin.js):
 *
 *   frontend/admin.css  – compiled Tailwind (also committed for no-build hosts)
 *   frontend/dist/admin.css + dist/admin.js + dist/admin.html – build output
 *
 * Edit admin.css ONLY through this build – never by hand.
 *
 * No CDN: Tailwind is compiled at build time, so the console works offline,
 * on the FastAPI static mount and on Cloudflare Pages, and runtime classes
 * injected by admin.js (e.g. `bg-emerald-50`) are guaranteed to exist.
 *
 * npm run build:admin   (also runs automatically as part of `npm run build`)
 */
import tailwindcss from '@tailwindcss/vite';
import fs from 'fs';
import path from 'path';
import {fileURLToPath} from 'url';
import {defineConfig, type Plugin} from 'vite';

const root = path.dirname(fileURLToPath(import.meta.url));

/**
 * The CSS is produced from a tiny throwaway entry that imports Tailwind. It is
 * replaced by dist/admin.js afterwards, so the emitted JS is never shipped.
 * Tailwind scans every file in the project, which covers admin.html + js/admin.js.
 */
function adminCssEntry(): Plugin {
  const virtualId = '\0leadpulse-admin-css-entry';
  const resolvedId = '@leadpulse-admin-css-entry';
  return {
    name: 'leadpulse-admin-css-entry',
    apply: 'build',
    resolveId(id) {
      return id === resolvedId ? virtualId : null;
    },
    load(id) {
      return id === virtualId ? 'import "./src/index.css";\n' : null;
    },
    buildStart() {
      this.emitFile({type: 'chunk', id: resolvedId, name: 'admin'});
    },
  };
}

function adminAssets(): Plugin {
  return {
    name: 'leadpulse-admin-assets',
    apply: 'build',
    /**
     * Vite injects the emitted <script>/<link> tags into EVERY .html entry it
     * finds — including index.html — and points them at the admin chunk. Those
     * tags are only correct for admin.html, so they are removed from every other
     * HTML file here. Never let a build overwrite the React entry.
     */
    transformIndexHtml: {
      order: 'post',
      handler(html: string, ctx: {filename: string}): string {
        if (/admin\.html$/i.test(ctx.filename)) return html;
        // Two things can go wrong on other entries: Vite injects the admin tags,
        // or it injects nothing at all (leaving the app entry without a bundle).
        // Both are repaired here — strip admin tags, then make sure the React
        // entry really references a bundled module script.
        html = html
          .replace(/\n?\s*<script[^>]+src="\/admin\.js"[^>]*><\/script>/gi, '')
          .replace(/\n?\s*<link[^>]+href="\/admin\.css"[^>]*>/gi, '');
        if (/index\.html$/i.test(ctx.filename) && !/type="module"[^>]+src="\/assets\//i.test(html)) {
          const assetDir = path.resolve(root, 'dist', 'assets');
          const files = fs.existsSync(assetDir) ? fs.readdirSync(assetDir) : [];
          let bundle: string | undefined;
          let styles: string | undefined;
          let newest = 0;
          for (const file of files) {
            const full = path.join(assetDir, file);
            const stamp = fs.statSync(full).mtimeMs;
            if (/^index-.*\.js$/.test(file) && stamp > newest) {
              bundle = `/assets/${file}`;
              newest = stamp;
            }
            if (/^index-.*\.css$/.test(file) && (!styles || stamp >= newest)) styles = `/assets/${file}`;
          }
          if (!bundle) {
            throw new Error('React bundle missing from dist/assets — run `npm run build` once more.');
          }
          html = html.replace(
            '</head>',
            `    <script type="module" crossorigin src="${bundle}"></script>${
              styles ? `\n    <link rel="stylesheet" crossorigin href="${styles}">` : ''
            }\n  </head>`
          );
        }
        return html;
      },
    },
    closeBundle(error?: Error): void {
      if (error) return;
      const distDir = path.resolve(root, 'dist');
      fs.mkdirSync(distDir, {recursive: true});
      // admin.html ships as-is: it references ./admin.css and ./js/admin.js (both
      // present next to it in dist/).
      fs.copyFileSync(path.resolve(root, 'admin.html'), path.join(distDir, 'admin.html'));
      fs.copyFileSync(path.resolve(root, 'js/admin.js'), path.join(distDir, 'admin.js'));

      // Guard against an empty or class-purged stylesheet AND against the admin
      // chunk leaking into the app entry (that renders a blank page).
      const cssPath = path.join(distDir, 'admin.css');
      const css = fs.existsSync(cssPath) ? fs.readFileSync(cssPath, 'utf8') : '';
      const required = ['bg-emerald-50', 'text-emerald-700', 'bg-amber-50', 'text-amber-700', 'bg-rose-50', 'text-rose-700', 'bg-indigo-50', 'bg-blue-600'];
      const missing = required.filter(cls => !css.includes(cls));
      if (css.length < 5000 || missing.length) {
        throw new Error(`admin.css looks wrong (${css.length} bytes, missing: ${missing.join(', ') || 'n/a'}).`);
      }
      const appEntry = path.join(distDir, 'index.html');
      if (fs.existsSync(appEntry) && fs.readFileSync(appEntry, 'utf8').includes('admin.js')) {
        throw new Error('admin.js leaked into dist/index.html (the React app would render blank).');
      }
      // Committed copy so hosts that serve /frontend directly (no build step)
      // still get fully compiled styles instead of the old Tailwind CDN.
      fs.copyFileSync(cssPath, path.resolve(root, 'admin.css'));
      console.log(`✓ admin console → frontend/admin.css (${(css.length / 1024).toFixed(1)} kB) + dist/{admin.html,admin.js,admin.css}`);
    },
  };
}

export default defineConfig(() => ({
  publicDir: false as const,
  plugins: [tailwindcss(), adminCssEntry(), adminAssets()],
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    cssCodeSplit: false,
    target: 'es2020',
    assetsInlineLimit: 0,
    rollupOptions: {
      output: {
        entryFileNames: 'admin.js',
        assetFileNames: 'admin.[ext]',
      },
    },
  },
}));
