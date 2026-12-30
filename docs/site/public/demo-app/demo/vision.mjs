// The camera page's models, loaded in the browser from their public hosts. The picture never leaves the page.
// Luna serves MediaPipe from her own server; index.html's import map points that address here.
const VERSION = '0.10.21'
const CDN = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${VERSION}`
const MODELS = 'https://storage.googleapis.com/mediapipe-models'
const mp = await import(`${CDN}/vision_bundle.mjs`)
let files = null
const fileset = () => (files ??= mp.FilesetResolver.forVisionTasks(`${CDN}/wasm`))

export const FilesetResolver = { forVisionTasks: fileset }
// Without a graphics card the browser imitates one, which is far slower than the processor.
const hasGpu = () => {
  const gl = document.createElement('canvas').getContext('webgl2'), info = gl?.getExtension('WEBGL_debug_renderer_info')
  return Boolean(gl) && !/basic render|swiftshader|llvmpipe|software/i.test(info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : '')
}
export const PoseLandmarker = {
  createFromOptions: (set, options) => mp.PoseLandmarker.createFromOptions(set, {
    ...options, baseOptions: { delegate: hasGpu() ? options.baseOptions.delegate : 'CPU', modelAssetPath: `${MODELS}/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task` },
  }),
}

let detector = null
let known = []                  // last round's things, so each keeps its id
let nextId = 1
const overlap = (a, b) => {
  const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]), h = Math.min(a[3], b[3]) - Math.max(a[1], b[1])
  if (w <= 0 || h <= 0) return 0
  const area = r => (r[2] - r[0]) * (r[3] - r[1])
  return w * h / (area(a) + area(b) - w * h)
}

// What Luna's /api/vision/detect answers: things in the frame, boxes as 0-1 fractions.
export async function detect(blob) {
  detector ??= mp.ObjectDetector.createFromOptions(await fileset(), {
    baseOptions: { modelAssetPath: `${MODELS}/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite` },
    runningMode: 'IMAGE', scoreThreshold: 0.4, maxResults: 12,
  })
  let model
  try { model = await detector } catch (error) { detector = null; throw error }
  const image = await createImageBitmap(blob)
  const started = performance.now()
  const found = model.detect(image).detections.map(d => {
    const b = d.boundingBox
    return { label: d.categories[0].categoryName, confidence: d.categories[0].score,
      box: [b.originX / image.width, b.originY / image.height, (b.originX + b.width) / image.width, (b.originY + b.height) / image.height] }
  })
  image.close()
  const free = [...known]
  known = found.map(o => {
    const at = free.findIndex(k => k.label === o.label && overlap(k.box, o.box) > 0.2)
    return { ...o, id: at < 0 ? nextId++ : free.splice(at, 1)[0].id, occluded: false }
  })
  return { objects: known, moved: [], elapsed_ms: performance.now() - started }
}
