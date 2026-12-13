import { unzipSync, zipSync } from 'three/examples/jsm/libs/fflate.module.js'

const THREE_MF_PRODUCTION_NAMESPACE =
  'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'

export function cameraClipPlanesForModel(maxDimension: number): { near: number; far: number } {
  if (!Number.isFinite(maxDimension) || maxDimension <= 0) {
    throw new RangeError('Размер модели должен быть конечным положительным числом.')
  }

  return {
    near: maxDimension * 0.001,
    far: maxDimension * 100,
  }
}

export function normalizeModelFormat(format: string): 'STL' | 'OBJ' | '3MF' {
  const normalized = format.trim().toUpperCase()
  if (normalized === 'STL' || normalized === 'OBJ' || normalized === '3MF') {
    return normalized
  }
  throw new Error(`Формат модели «${format}» не поддерживается для предпросмотра.`)
}

export function order3mfModelParts(
  modelParts: string[],
  dependencies: Map<string, string[]>,
): string[] {
  const knownParts = new Set(modelParts)
  const visited = new Set<string>()
  const visiting = new Set<string>()
  const ordered: string[] = []

  const visit = (part: string) => {
    if (visited.has(part)) return
    if (visiting.has(part)) {
      throw new Error('В файле 3MF обнаружена циклическая ссылка между частями модели.')
    }

    visiting.add(part)
    for (const dependency of dependencies.get(part) ?? []) {
      if (knownParts.has(dependency)) visit(dependency)
    }
    visiting.delete(part)
    visited.add(part)
    ordered.push(part)
  }

  modelParts.forEach(visit)
  return ordered
}

export function threeMfComponentPath(component: {
  getAttribute(name: string): string | null
  getAttributeNS(namespace: string | null, localName: string): string | null
}): string | null {
  return component.getAttributeNS(THREE_MF_PRODUCTION_NAMESPACE, 'path')
    || component.getAttribute('path')
}

function resolveModelPartPath(source: string, target: string): string {
  const normalizedTarget = target.replace(/\\/g, '/')
  const combined = normalizedTarget.startsWith('/')
    ? normalizedTarget.slice(1)
    : `${source.slice(0, source.lastIndexOf('/') + 1)}${normalizedTarget}`
  const segments: string[] = []

  for (const segment of combined.split('/')) {
    if (!segment || segment === '.') continue
    if (segment === '..') segments.pop()
    else segments.push(segment)
  }

  return segments.join('/')
}

export function prepareThreeMfForParsing(buffer: ArrayBuffer): ArrayBuffer {
  const compressed = new Uint8Array(buffer)
  const modelFiles = unzipSync(compressed, {
    filter: file => /^3D\/.*\.model$/.test(file.name),
  })
  const modelParts = Object.keys(modelFiles)
  const modelPartSet = new Set(modelParts)
  const dependencies = new Map<string, string[]>()
  const decoder = new TextDecoder()

  for (const part of modelParts) {
    const xml = new DOMParser().parseFromString(decoder.decode(modelFiles[part]), 'application/xml')
    const refs = Array.from(xml.getElementsByTagNameNS('*', 'component'))
      .map(threeMfComponentPath)
      .filter((target): target is string => !!target)
      .map(target => resolveModelPartPath(part, target))
      .filter(target => modelPartSet.has(target))
    dependencies.set(part, refs)
  }

  const orderedParts = order3mfModelParts(modelParts, dependencies)
  if (orderedParts.every((part, index) => part === modelParts[index])) return buffer

  const files = unzipSync(compressed)
  const partSet = new Set(modelParts)
  const orderedFiles: Record<string, Uint8Array> = {}
  let nextModelPart = 0

  for (const name of Object.keys(files)) {
    const outputName = partSet.has(name) ? orderedParts[nextModelPart++] : name
    orderedFiles[outputName] = files[outputName]
  }

  const repacked = zipSync(orderedFiles, { level: 1 })
  return repacked.buffer.slice(
    repacked.byteOffset,
    repacked.byteOffset + repacked.byteLength,
  ) as ArrayBuffer
}
