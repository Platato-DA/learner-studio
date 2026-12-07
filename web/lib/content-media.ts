const RASTER_DATA_IMAGE =
  /^data:image\/(?:png|jpe?g|gif|webp|bmp|tiff?|avif);base64,[a-z0-9+/=\s]+$/i;
const RELATIVE_BASE = "https://content-media.invalid";

export function isRasterDataImage(value: string): boolean {
  return RASTER_DATA_IMAGE.test(value);
}

/** Network URLs need deliberate activation unless they use the app's origin. */
export function contentMediaSource(value?: string, origin?: string) {
  const source = value?.replace(/[\t\r\n]/g, "").trim() ?? "";
  if (!source || source.startsWith("#")) return null;
  if (isRasterDataImage(source)) return { kind: "local", url: source } as const;
  try {
    const parsed = new URL(source, origin || RELATIVE_BASE);
    const isLocal = origin
      ? parsed.origin === origin
      : parsed.origin === RELATIVE_BASE && !/^(?:[a-z][a-z0-9+.-]*:|[\\/]{2})/i.test(source);
    if (parsed.protocol === "blob:" && isLocal) return { kind: "local", url: source } as const;
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
    return isLocal
      ? { kind: "local", url: source } as const
      : { kind: "remote", url: parsed.href } as const;
  } catch {
    return null;
  }
}
