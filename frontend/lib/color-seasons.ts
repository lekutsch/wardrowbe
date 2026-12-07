// Mirrors backend/app/data/color_seasons.json (checked by tests/color-seasons.test.ts).
// Seasonal colour analysis types (Farbtypen). Informational only: they never weigh suggestions.

export const COLOR_SEASON_FAMILIES = ['spring', 'summer', 'autumn', 'winter'] as const;
export type ColorSeasonFamily = (typeof COLOR_SEASON_FAMILIES)[number];

export interface ColorSeason {
  value: string;
  family: ColorSeasonFamily;
  flattering: readonly string[];
  unflattering: readonly string[];
}

export const COLOR_SEASONS: readonly ColorSeason[] = [
  {
    value: 'spring',
    family: 'spring',
    flattering: ['cream', 'beige', 'tan', 'yellow', 'orange', 'gold', 'green', 'light-blue', 'pink', 'red'],
    unflattering: ['black', 'gray', 'silver', 'burgundy', 'purple'],
  },
  {
    value: 'light-spring',
    family: 'spring',
    flattering: ['cream', 'beige', 'light-blue', 'pink', 'yellow', 'tan', 'gold', 'green'],
    unflattering: ['black', 'burgundy', 'brown', 'olive', 'purple', 'silver'],
  },
  {
    value: 'true-spring',
    family: 'spring',
    flattering: ['cream', 'tan', 'yellow', 'orange', 'gold', 'green', 'red', 'light-blue'],
    unflattering: ['black', 'gray', 'silver', 'burgundy', 'purple', 'white'],
  },
  {
    value: 'bright-spring',
    family: 'spring',
    flattering: ['red', 'orange', 'yellow', 'green', 'blue', 'pink', 'navy', 'white', 'light-blue'],
    unflattering: ['olive', 'brown', 'beige', 'tan', 'gray', 'burgundy'],
  },
  {
    value: 'summer',
    family: 'summer',
    flattering: ['light-blue', 'blue', 'navy', 'pink', 'purple', 'gray', 'silver', 'burgundy'],
    unflattering: ['orange', 'gold', 'yellow', 'olive', 'black', 'brown', 'tan'],
  },
  {
    value: 'light-summer',
    family: 'summer',
    flattering: ['light-blue', 'pink', 'purple', 'gray', 'silver', 'blue', 'white'],
    unflattering: ['black', 'brown', 'orange', 'olive', 'burgundy', 'gold'],
  },
  {
    value: 'true-summer',
    family: 'summer',
    flattering: ['navy', 'blue', 'light-blue', 'pink', 'purple', 'gray', 'silver', 'burgundy'],
    unflattering: ['orange', 'gold', 'yellow', 'olive', 'tan', 'brown', 'black'],
  },
  {
    value: 'soft-summer',
    family: 'summer',
    flattering: ['gray', 'navy', 'blue', 'pink', 'purple', 'silver', 'burgundy', 'beige'],
    unflattering: ['black', 'white', 'orange', 'yellow', 'gold', 'red'],
  },
  {
    value: 'autumn',
    family: 'autumn',
    flattering: ['olive', 'brown', 'tan', 'beige', 'cream', 'gold', 'orange', 'yellow', 'green', 'burgundy'],
    unflattering: ['black', 'white', 'gray', 'silver', 'pink', 'light-blue', 'purple'],
  },
  {
    value: 'soft-autumn',
    family: 'autumn',
    flattering: ['beige', 'tan', 'olive', 'green', 'brown', 'cream', 'gold', 'pink'],
    unflattering: ['black', 'white', 'silver', 'purple', 'red', 'light-blue'],
  },
  {
    value: 'true-autumn',
    family: 'autumn',
    flattering: ['olive', 'brown', 'tan', 'gold', 'orange', 'yellow', 'green', 'cream', 'red'],
    unflattering: ['black', 'white', 'gray', 'silver', 'pink', 'light-blue', 'purple'],
  },
  {
    value: 'deep-autumn',
    family: 'autumn',
    flattering: ['brown', 'burgundy', 'olive', 'gold', 'orange', 'green', 'navy', 'red', 'black'],
    unflattering: ['pink', 'light-blue', 'silver', 'gray', 'white', 'beige'],
  },
  {
    value: 'winter',
    family: 'winter',
    flattering: ['black', 'white', 'navy', 'blue', 'red', 'burgundy', 'purple', 'gray', 'silver', 'pink'],
    unflattering: ['beige', 'tan', 'cream', 'orange', 'gold', 'olive', 'brown', 'yellow'],
  },
  {
    value: 'bright-winter',
    family: 'winter',
    flattering: ['black', 'white', 'red', 'blue', 'pink', 'purple', 'green', 'silver', 'navy'],
    unflattering: ['beige', 'tan', 'brown', 'olive', 'gold', 'orange', 'cream'],
  },
  {
    value: 'true-winter',
    family: 'winter',
    flattering: ['black', 'white', 'navy', 'blue', 'red', 'burgundy', 'purple', 'silver', 'gray'],
    unflattering: ['beige', 'tan', 'cream', 'orange', 'gold', 'olive', 'brown', 'yellow'],
  },
  {
    value: 'deep-winter',
    family: 'winter',
    flattering: ['black', 'white', 'burgundy', 'navy', 'red', 'purple', 'green', 'silver', 'gray'],
    unflattering: ['beige', 'tan', 'orange', 'gold', 'yellow', 'pink', 'light-blue'],
  },
];

export const COLOR_SEASON_VALUES = COLOR_SEASONS.map((s) => s.value);

export function findColorSeason(value: string | null | undefined): ColorSeason | undefined {
  return value ? COLOR_SEASONS.find((s) => s.value === value) : undefined;
}
