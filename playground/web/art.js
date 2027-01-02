// The singer on the wire, and the small one that is every note on the staff.
// A northern mockingbird: grey, pale below, white in the wing and the tail.
// Drawn by Claude; see docs/ai-use.md.
export const PERCH = [103, 150];                          // where its feet hold the wire
export const birdArt = `<svg id="singer" viewBox="0 0 200 216" aria-hidden="true">
  <path d="M116 122L170 210L185 205L138 106Z" fill="#30373a"/>
  <path d="M118 126L170 210L176 208L126 124Z" fill="#dfe0d9"/>
  <path d="M57 41C57 24 74 14 91 20C104 25 108 38 115 50C132 64 145 88 144 110C143 126 131 136 114 136C90 136 68 118 61 94C56 77 59 63 59 54C58 49 57 46 57 41Z" fill="#8a9496"/>
  <path d="M59 54C59 63 56 77 61 94C68 118 90 136 114 136C124 136 132 133 137 127C116 124 96 108 86 86C80 72 71 60 59 54Z" fill="#d9dad2"/>
  <path d="M92 64C112 60 134 82 147 110C153 124 158 138 160 152C146 148 122 132 105 110C93 94 84 72 92 64Z" fill="#454e52"/>
  <path d="M97 84C108 90 122 100 134 114L128 115C116 104 105 97 98 93Z" fill="#e6e7e0"/>
  <path d="M104 106C114 110 128 119 141 132L134 132C122 122 113 117 108 114Z" fill="#e6e7e0"/>
  <path class="upper" d="M60 33C50 34 40 36 30 42C40 42 50 42 59 42Z" fill="#1d2224"/>
  <path class="lower" d="M59 42C51 43 43 44 34 45C43 48 52 49 60 47Z" fill="#1d2224"/>
  <path d="M59 40L73 36" stroke="#3d4649" stroke-width="3.5" stroke-linecap="round"/>
  <circle cx="76" cy="36" r="4.6" fill="#d9b348"/><circle cx="75.600" cy="36" r="2.700" fill="#0c0e0f"/>
  <path d="M96 134L97 150M112 136L110 150" stroke="#1d2224" stroke-width="3.5"/>
  <path d="M90 151C93 146 100 146 103 151M104 151C107 146 114 146 117 151" stroke="#1d2224" stroke-width="4" fill="none" stroke-linecap="round"/>
</svg>`;

export const noteBird = '<path d="M-10 -5C-10 -11 -3 -13 0 -9C4 -6 9 -5 12 -1L19 -6L14 2C10 7 -2 7 -6 2C-8 0 -9 -2 -9.500 -4L-15 -5Z"/><path d="M-1 4V8M4 4V8" class="leg"/>';
