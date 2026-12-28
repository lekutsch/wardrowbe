import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { sourceFiles } from './source-files'

const css = readFileSync(join(__dirname, '../app/globals.css'), 'utf8')

describe('nothing ends up out of reach', () => {
  it('foil animations only move transform and opacity', () => {
    // Anything else is repainted on every tick and starves scrolling in Safari.
    const blocks = Array.from(css.matchAll(/@keyframes [\w-]+ \{([\s\S]*?)\n\}/g)).map((m) => m[1])
    expect(blocks.length).toBeGreaterThan(0)
    const animated = blocks.flatMap((b) => Array.from(b.matchAll(/^\s+([\w-]+):/gm)).map((m) => m[1]))
    expect(animated.filter((p) => p !== 'transform' && p !== 'opacity')).toEqual([])
  })

  it('no grid column can be pushed past the screen by a long name', () => {
    // A bare 1fr column grows to its longest unbroken line; minmax(0,1fr) lets it truncate.
    const bad = sourceFiles().filter((f) => /grid-cols-\[[^\]]*_1fr\]/.test(f.text)).map((f) => f.path)
    expect(bad).toEqual([])
  })

  it('no ScrollArea is sized by max-height, which cuts the list instead of scrolling it', () => {
    const bad = sourceFiles()
      .filter((f) => /<ScrollArea className="[^"]*max-h-/.test(f.text))
      .map((f) => f.path)
    expect(bad).toEqual([])
  })
})
