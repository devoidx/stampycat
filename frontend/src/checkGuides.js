// "How to check" guides shown under the model's questions. Matched by keywords in the question
// text, so they work whatever wording the model uses. Written by hand, not by the model.

export const GUIDES = [
  {
    match: /perf|gauge|teeth|holes/i,
    title: 'Measuring perforations',
    steps: [
      'Perforation gauge = number of holes (or teeth) in 2 cm. You need a perforation gauge: a cheap card or plastic ruler from any stamp shop.',
      'Lay the stamp on the gauge and slide it until the dots on one row sit exactly in the centre of the holes along one edge.',
      'Measure the top/bottom edge and a side edge separately. If they differ, it is written horizontal × vertical, e.g. 15 × 14.',
      'A phone photo can\'t do this reliably: perforations are only meaningful at a known scale.',
    ],
  },
  {
    match: /watermark|wmk/i,
    title: 'Finding the watermark',
    steps: [
      'Turn the stamp face down on a black surface (a black watermark tray is ideal) and look at it at a low angle under a lamp.',
      'If nothing shows, a few drops of proper watermark fluid make it stand out for a moment. Use stamp watermark fluid, not household solvents, and let the stamp dry before handling.',
      'Seen from the back, the watermark is reversed. Note whether it\'s upright, inverted or sideways: those are different catalogue varieties.',
      'Many modern stamps have no watermark at all. "None" is a valid answer.',
    ],
  },
  {
    match: /phosphor|band|fluoresc|uv\b|ultraviolet/i,
    title: 'Counting phosphor bands',
    steps: [
      'Without a lamp: tilt the stamp towards a light so it reflects at a low angle. The bands show as vertical stripes that are duller or shinier than the rest of the surface.',
      'With a shortwave UV lamp in a dark room the bands glow clearly. Don\'t look at the lamp itself; shortwave UV is harmful to eyes.',
      'Count them and note where they sit: one centre band, one band at the left or right, or two bands (one each side).',
      'Pre-1960s GB stamps have no phosphor.',
    ],
  },
  {
    match: /hinge|mounted|never hinged|\bmnh\b/i,
    title: 'Mint, hinged or used?',
    steps: [
      'Used: there is a postmark or cancellation on the front. "Fine used" means it is light and neat and leaves the design clear.',
      'Unused: no postmark. Now turn it over (use stamp tongs, not fingers).',
      'MNH (mint, never hinged): full, smooth, undisturbed gum on the back, with no hinge or hinge mark.',
      'Mounted mint: a hinge, or the mark where one was (a small disturbed or thinned patch of gum), is visible.',
      'No gum at all on an unused stamp is usually listed as "unused, no gum"; note that in the notes field.',
      'CTO (cancelled to order): a neat, often complete corner postmark on a stamp that still has its gum, applied before sale rather than in the post.',
    ],
  },
  {
    match: /\bgum\b|pva|dextrin|gum arabic|adhesive/i,
    title: 'Identifying the gum (mint stamps only)',
    steps: [
      'Only applies to unused stamps with gum. Used or soaked stamps: answer "Can\'t tell".',
      'Gum arabic: shiny, often slightly yellowish or crazed.',
      'PVA: matt and almost invisible, as if there were no gum.',
      'PVA with dextrin (later Machins): matt with a faint greenish or bluish tint.',
      'Compare against a stamp you know if you can; side by side the difference is easier to see.',
    ],
  },
  {
    match: /plate( number)?|check letters|corner letters/i,
    title: 'Finding plate numbers or letters',
    steps: [
      'Use a magnifier (×5 to ×10) in good light.',
      'Victorian line-engraved stamps (e.g. Penny Reds) have the plate number engraved in the side borders of the design, and check letters in the corners.',
      'Sheet margins (if attached) may also carry plate or cylinder numbers.',
    ],
  },
  {
    match: /shade|colour|color/i,
    title: 'Judging the shade',
    steps: [
      'Look in daylight, not under warm indoor bulbs; artificial light shifts colours.',
      'Shades are best judged against a colour key or a known example, not from memory or a phone screen.',
      'Faded or toned stamps can look like a different shade. If unsure, answer "Can\'t tell".',
    ],
  },
  {
    match: /paper|chalk|fluorescent brightener/i,
    title: 'Checking the paper',
    steps: [
      'Paper differences are subtle and many tests mark the stamp. Don\'t try them on anything valuable.',
      'Under UV light, papers with optical brighteners glow brighter than older papers.',
      'If you can\'t tell, say so: it\'s better than guessing.',
    ],
  },
]

// Terms explained wherever they appear (not tied to a question)
export const TERMS = [
  {
    match: /\bohms\b|o\.h\.m\.s|perfin|official/i,
    title: 'What does "OHMS" mean?',
    steps: [
      'OHMS stands for "On His (or Her) Majesty\'s Service": stamps set aside for government departments\' official mail.',
      'To stop them being used privately, some were punched with the letters O H M S in tiny holes (called "perfins", short for perforated initials); later ones were overprinted with the letters, or with a "G".',
      'Hold the stamp up to a light: punched letters show as a pattern of small holes through the middle of the stamp.',
      'Collectors catalogue them separately from the ordinary stamp, and "Large" and "Small" refer to the size of the punched letters.',
    ],
  },
  {
    match: /overprint|surcharge/i,
    title: 'Overprints and surcharges',
    steps: [
      'An overprint is extra printing added on top of a finished stamp: a new value (a surcharge), a place name, an anniversary, or "OHMS"/"SPECIMEN".',
      'It\'s usually in a different ink and sits over the design. Under a magnifier the overprint ink lies on top of the original printing.',
      'Overprinted stamps are separate catalogue entries, and forged overprints exist for valuable ones.',
    ],
  },
]

export const termFor = (text = '') => TERMS.find((t) => t.match.test(text))

export const guideFor = (questionText = '') => GUIDES.find((g) => g.match.test(questionText))
