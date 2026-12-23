// Read-only list hints from cloud Title. Native cached/live projections retain priority.
function wantsTitle(keys) {
  if (keys === undefined || keys === null) return true
  if (typeof keys.has === 'function') return keys.has('title')
  if (Array.isArray(keys)) return keys.includes('title')
  return true
}

export function installCloudTitleHints(ctx, titles) {
  ctx.inject(['sessionProjections'], child => {
    const projections = child.sessionProjections
    if (typeof projections?.getProjectionsFromCache !== 'function') return
    child.effect(() => {
      const original = projections.getProjectionsFromCache
      const wrapped = function(header, keys, options) {
        const block = original.call(this, header, keys, options)
        if (!wantsTitle(keys)) return block
        if (block?.values?.title !== undefined && block.values.title !== null) return block
        const title = titles.get(header.id)
        if (typeof title !== 'string' || title.length === 0) return block
        return {
          asOfSeq: block?.asOfSeq ?? 0,
          values: { ...block?.values, title },
          meta: block?.meta ?? {},
        }
      }
      projections.getProjectionsFromCache = wrapped
      return () => {
        if (projections.getProjectionsFromCache === wrapped) {
          projections.getProjectionsFromCache = original
        }
      }
    }, 'cloud Session title list hints')
  })
}
