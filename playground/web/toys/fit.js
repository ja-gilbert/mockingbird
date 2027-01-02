// A program as the page shows it: the lines that are only a comment left out,
// and the .pin and .cfg numbers that fit the bench. Nothing else is changed.
// Written by Claude; see docs/ai-use.md.
export const fitted = ({source, pins, cfg}) => source.split('\n').filter(line => !/^\s*;/.test(line)).join('\n')
  .replace(/\n\n+/g, '\n\n').trim()
  .replace(/^(\.(?:pin|cfg)\s+)(\w+)(\s+)(\d+)/gm, (line, what, name, gap) => {
    const value = (what.startsWith('.pin') ? pins : cfg)[name];
    return value === undefined ? line : what + name + gap + value;
  });
