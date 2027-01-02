// For node --import: a program in programs/ is a module that exports its
// text, as esbuild makes it for the page. Written by Claude; see docs/ai-use.md.
import {registerHooks} from 'node:module';
import {readFileSync} from 'node:fs';

registerHooks({
  load: (url, context, next) => url.endsWith('.s')
    ? {format: 'module', shortCircuit: true, source: `export default ${JSON.stringify(readFileSync(new URL(url), 'utf8'))}`}
    : next(url, context),
});
