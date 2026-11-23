/**
 * F2 / G1：镜头与人物锚点的一致性检查。
 *
 * 锚点由后端 anchor_kit 编译（`character.anchor`），前端只消费，不自己拼 token。
 * 老数据或接口尚未返回 anchor 时，回退到拆 `prompt_anchor` 的本地兜底逻辑。
 *
 * 两条规则（对应 v2.0 计划书 7.3 的 R7 / R1）：
 * - R7 角色缺席：绑了角色，但它的锚点 token 在提示词里完全没出现；
 * - R1 跨镜突变：相邻镜头绑了同一个角色，但其中一镜漏掉了某个固定外观 token
 *   —— 这正是"人物在镜头之间突然变样"的可观测信号。
 *
 * 两条规则都只提示，不自动改写提示词：绑定与文案始终由用户决定。
 */

import type { CharacterLike, Shot } from './types'

export type BindingIssue = {
  characterId: number
  name: string
  reason: string
}

export type DriftIssue = {
  characterId: number
  name: string
  /** 丢失 token 的那一镜 */
  shotId: number
  /** 参照镜（通常是前一个出场镜） */
  referenceShotId: number
  missing: string[]
}

/** 该角色所有参与注入的 token（immutable + identity + mutable）。 */
export function anchorTokens(character: CharacterLike): string[] {
  const anchor = character.anchor
  if (anchor) {
    const merged = [...anchor.immutable, ...anchor.identity, ...anchor.mutable]
    if (merged.length) return dedupe(merged)
  }
  // 兜底：后端未返回 anchor 时沿用 v1 的拆串逻辑。
  return dedupe(splitAnchorField(character.prompt_anchor))
}

/** 只取跨镜头必须保持一致的 token——突变校验只看这一层。 */
export function immutableTokens(character: CharacterLike): string[] {
  const anchor = character.anchor
  if (anchor && anchor.immutable.length) return dedupe(anchor.immutable)
  return dedupe(splitAnchorField(character.prompt_anchor))
}

function splitAnchorField(raw: string | undefined): string[] {
  return (raw ?? '')
    .replace(/，/g, ',')
    .split(',')
    .map((token) => token.trim())
    .filter(Boolean)
}

function normalize(text: string): string {
  return text.replace(/\s+/g, '').toLowerCase()
}

function dedupe(items: string[]): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  for (const item of items) {
    const token = item.trim()
    if (!token) continue
    const key = normalize(token)
    if (seen.has(key)) continue
    seen.add(key)
    result.push(token)
  }
  return result
}

function contains(haystack: string, needle: string): boolean {
  if (!needle) return false
  return haystack.toLowerCase().includes(needle.toLowerCase())
}

function promptOf(shot: Shot): string {
  return `${shot.prompt}\n${shot.runwayPrompt}`
}

/** 返回该镜缺失的角色（空数组表示一致）。 */
export function checkBindings(shot: Shot, characters: CharacterLike[]): BindingIssue[] {
  const ids = shot.character_ids ?? []
  if (!ids.length) return []

  const haystack = promptOf(shot)
  const issues: BindingIssue[] = []

  for (const id of ids) {
    const character = characters.find((item) => item.id === id)
    if (!character) {
      issues.push({ characterId: id, name: `#${id}`, reason: '角色已被删除' })
      continue
    }
    const tokens = anchorTokens(character)
    const matched =
      contains(haystack, character.name) || tokens.some((token) => contains(haystack, token))
    if (!matched) {
      issues.push({ characterId: id, name: character.name, reason: '提示词里没有出现该角色' })
    }
  }
  return issues
}

/**
 * R1 跨镜突变：同一角色在相邻出场镜之间丢了固定外观 token。
 *
 * 只和「上一个出场镜」比较，而不是和锚点全集比较：后者会把每一个漏词
 * 都报一遍，噪声太大；突变的本质是"前一镜还在、这一镜没了"。
 */
export function checkDrift(shots: Shot[], characters: CharacterLike[]): DriftIssue[] {
  const issues: DriftIssue[] = []
  // 每个角色上一次出场的镜头与当时命中的 token
  const lastSeen = new Map<number, { shotId: number; hits: Set<string> }>()

  for (const shot of shots) {
    const haystack = promptOf(shot)
    for (const id of shot.character_ids ?? []) {
      const character = characters.find((item) => item.id === id)
      if (!character) continue
      const tokens = immutableTokens(character)
      if (!tokens.length) continue

      const hits = new Set<string>()
      for (const token of tokens) {
        if (contains(haystack, token)) hits.add(normalize(token))
      }

      const previous = lastSeen.get(id)
      if (previous && previous.hits.size) {
        const missing = tokens.filter(
          (token) => previous.hits.has(normalize(token)) && !hits.has(normalize(token)),
        )
        if (missing.length) {
          issues.push({
            characterId: id,
            name: character.name,
            shotId: shot.id,
            referenceShotId: previous.shotId,
            missing,
          })
        }
      }
      // 命中为空时不覆盖参照镜：那一镜大概率是漏配（由 R7 负责报），
      // 用它当参照会让后面的镜头全部"看起来正常"。
      if (hits.size) lastSeen.set(id, { shotId: shot.id, hits })
    }
  }
  return issues
}

/** 把绑定角色的锚点合并进项目锚点（用于微调请求）。 */
export function mergeAnchors(
  base: string[],
  shot: Shot,
  characters: CharacterLike[],
): string[] {
  const ids = new Set(shot.character_ids ?? [])
  const merged = [...base]
  for (const character of characters) {
    if (!ids.has(character.id)) continue
    merged.push(...anchorTokens(character))
  }
  return dedupe(merged)
}

/** 生成"注入锚点"后的一句话前缀。 */
export function anchorPrefix(shot: Shot, characters: CharacterLike[]): string {
  return mergeAnchors([], shot, characters).join(', ')
}

/** 收集请求要带的结构化锚点（后端 character_anchors 字段）。 */
export function structuredAnchors(
  characters: CharacterLike[],
  ids: number[],
): CharacterLike['anchor'][] {
  const picked = new Set(ids)
  return characters
    .filter((item) => picked.has(item.id))
    .map((item) => item.anchor ?? fallbackAnchor(item))
    .filter((item): item is NonNullable<CharacterLike['anchor']> => Boolean(item))
}

function fallbackAnchor(character: CharacterLike): CharacterLike['anchor'] {
  const immutable = dedupe(splitAnchorField(character.prompt_anchor))
  if (!immutable.length) return null
  return {
    character_id: character.id,
    name: character.name,
    immutable,
    identity: [],
    mutable: [],
    sources: [],
  }
}
