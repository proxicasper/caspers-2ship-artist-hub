"""
Pure-Python N64/OTR texture decoders.

Supports the following texture formats (matching clocktown_textures.py):
- Type 1: RGBA32 (32-bit, 4 bytes per pixel)
- Type 2: RGBA16 (16-bit, 2 bytes per pixel, 5-5-5-1)
- Type 3: CI4 (4-bit color index, 16-color palette)
- Type 4: CI8 (8-bit color index, 256-color palette) 
- Type 5: I4 (4-bit intensity)
- Type 6: I8 (8-bit intensity)
- Type 7: IA4 (4-bit intensity + alpha, 3+1 bits)
- Type 8: IA8 (8-bit intensity + alpha, 4+4 bits)
- Type 9: IA16 (16-bit intensity + alpha, 8+8 bits)

Also provides PNG encoding for export.
"""

import struct
import zlib
from typing import List, Tuple, Optional, Dict, Any
from io import BytesIO

# Bits per pixel for each texture type
BITS_PER_PIXEL = {
    1: 32,  # RGBA32
    2: 16,  # RGBA16
    3: 4,   # CI4
    4: 8,   # CI8
    5: 4,   # I4
    6: 8,   # I8
    7: 4,   # IA4
    8: 8,   # IA8
    9: 16,  # IA16
}

# Texture format names for debugging
TEXTURE_FORMAT_NAMES = {
    1: "RGBA32",
    2: "RGBA16",
    3: "CI4",
    4: "CI8",
    5: "I4",
    6: "I8",
    7: "IA4",
    8: "IA8",
    9: "IA16",
}


def expand_5bit(v: int) -> int:
    """Expand 5-bit value to 8-bit (0-31 -> 0-255)."""
    return (v << 3) | (v >> 2)


def decode_rgba32(data: bytes, width: int, height: int) -> bytes:
    """Decode RGBA32 texture (type 1)."""
    expected = width * height * 4
    if len(data) < expected:
        raise ValueError(f"RGBA32 data too short: {len(data)} < {expected}")
    return data[:expected]


def has_meaningful_alpha(rgba_data: bytes) -> bool:
    """Return whether RGBA pixels contain visible transparency or partial opacity."""
    if len(rgba_data) % 4:
        raise ValueError("RGBA pixel data length must be divisible by 4")
    has_nonopaque = False
    has_visible = False
    for offset in range(3, len(rgba_data), 4):
        alpha = rgba_data[offset]
        has_nonopaque |= alpha < 255
        has_visible |= alpha > 0
        if has_nonopaque and has_visible:
            return True
    return False


# Alpha values counted as "in between": partly see-through, not just a stray value next to 0 or 255.
SOFT_ALPHA_RANGE = range(16, 240)
_SOFT_ALPHA_TABLE = bytes(1 if value in SOFT_ALPHA_RANGE else 0 for value in range(256))


def has_soft_alpha(rgba_data: bytes) -> bool:
    """Return whether RGBA pixels fade (some alpha between see-through and solid)."""
    if len(rgba_data) % 4:
        raise ValueError("RGBA pixel data length must be divisible by 4")
    return 1 in rgba_data[3::4].translate(_SOFT_ALPHA_TABLE)


def decode_rgba16(data: bytes, width: int, height: int, swap: bool = False) -> bytes:
    """Decode RGBA16 texture (type 2) - 5-5-5-1 format."""
    expected = width * height * 2
    if len(data) < expected:
        raise ValueError(f"RGBA16 data too short: {len(data)} < {expected}")
    
    out = bytearray(expected * 2)  # 4 bytes per pixel output
    for i in range(width * height):
        offset = i * 2
        if swap:
            v = (data[offset + 1] << 8) | data[offset]
        else:
            v = (data[offset] << 8) | data[offset + 1]
        
        r = expand_5bit((v >> 11) & 0x1F)
        g = expand_5bit((v >> 6) & 0x1F)
        b = expand_5bit((v >> 1) & 0x1F)
        a = 255 if (v & 1) else 0
        
        out[i * 4] = r
        out[i * 4 + 1] = g
        out[i * 4 + 2] = b
        out[i * 4 + 3] = a
    
    return bytes(out)


def decode_ci4(
    data: bytes,
    width: int,
    height: int,
    palette: List[Tuple[int, int, int, int]],
    palette_index: int = 0,
) -> bytes:
    """Decode CI4 texture (type 3) - 4-bit color index with 16-color palette."""
    expected = (width * height + 1) // 2
    if len(data) < expected:
        raise ValueError(f"CI4 data too short: {len(data)} < {expected}")

    if not 0 <= palette_index < 16:
        raise ValueError(f"CI4 palette index out of range: {palette_index}")
    palette_offset = 0
    if len(palette) > 16:
        palette_offset = palette_index * 16
        if palette_offset + 16 > len(palette):
            raise ValueError(
                f"CI4 palette {palette_index} is incomplete "
                f"({len(palette)} colors available)"
            )
    if len(palette) < 16:
        palette = list(palette) + [(0, 0, 0, 0)] * (16 - len(palette))

    out = bytearray(width * height * 4)
    for i in range(width * height):
        byte_idx = i // 2
        nibble = (data[byte_idx] >> 4) if (i % 2 == 0) else (data[byte_idx] & 0xF)
        r, g, b, a = palette[palette_offset + nibble]
        out[i * 4] = r
        out[i * 4 + 1] = g
        out[i * 4 + 2] = b
        out[i * 4 + 3] = a
    
    return bytes(out)


def decode_ci8(data: bytes, width: int, height: int, palette: List[Tuple[int, int, int, int]]) -> bytes:
    """Decode CI8 texture (type 4) - 8-bit color index with 256-color palette."""
    expected = width * height
    if len(data) < expected:
        raise ValueError(f"CI8 data too short: {len(data)} < {expected}")
    
    if len(palette) < 256:
        palette = list(palette) + [(0, 0, 0, 0)] * (256 - len(palette))
    
    out = bytearray(width * height * 4)
    for i in range(width * height):
        idx = data[i]
        r, g, b, a = palette[idx]
        out[i * 4] = r
        out[i * 4 + 1] = g
        out[i * 4 + 2] = b
        out[i * 4 + 3] = a
    
    return bytes(out)


def decode_i4(data: bytes, width: int, height: int) -> bytes:
    """Decode I4 texture (type 5) - 4-bit intensity."""
    expected = (width * height + 1) // 2
    if len(data) < expected:
        raise ValueError(f"I4 data too short: {len(data)} < {expected}")
    
    out = bytearray(width * height * 4)
    for i in range(width * height):
        byte_idx = i // 2
        nibble = (data[byte_idx] >> 4) if (i % 2 == 0) else (data[byte_idx] & 0xF)
        v = nibble * 17
        out[i * 4] = v
        out[i * 4 + 1] = v
        out[i * 4 + 2] = v
        out[i * 4 + 3] = 255
    
    return bytes(out)


def decode_i8(data: bytes, width: int, height: int) -> bytes:
    """Decode I8 texture (type 6) - 8-bit intensity."""
    expected = width * height
    if len(data) < expected:
        raise ValueError(f"I8 data too short: {len(data)} < {expected}")
    
    out = bytearray(width * height * 4)
    for i in range(width * height):
        v = data[i]
        out[i * 4] = v
        out[i * 4 + 1] = v
        out[i * 4 + 2] = v
        out[i * 4 + 3] = 255
    
    return bytes(out)


def decode_ia4(data: bytes, width: int, height: int) -> bytes:
    """Decode IA4 texture (type 7), with 3-bit intensity and 1-bit alpha per nibble."""
    expected = (width * height + 1) // 2
    if len(data) < expected:
        raise ValueError(f"IA4 data too short: {len(data)} < {expected}")

    out = bytearray(width * height * 4)
    for i in range(width * height):
        byte = data[i // 2]
        nibble = byte >> 4 if i % 2 == 0 else byte & 0x0F
        intensity3 = nibble >> 1
        intensity8 = intensity3 * 0x24
        out[i * 4] = intensity8
        out[i * 4 + 1] = intensity8
        out[i * 4 + 2] = intensity8
        out[i * 4 + 3] = 255 if nibble & 1 else 0
    return bytes(out)


def decode_ia8(data: bytes, width: int, height: int) -> bytes:
    """Decode IA8 texture (type 8) - 4-bit intensity + 4-bit alpha."""
    expected = width * height
    if len(data) < expected:
        raise ValueError(f"IA8 data too short: {len(data)} < {expected}")
    
    out = bytearray(width * height * 4)
    for i in range(width * height):
        v = data[i]
        intensity = (v >> 4) * 17
        alpha = (v & 0xF) * 17
        out[i * 4] = intensity
        out[i * 4 + 1] = intensity
        out[i * 4 + 2] = intensity
        out[i * 4 + 3] = alpha
    
    return bytes(out)


def decode_ia16(data: bytes, width: int, height: int, swap: bool = False) -> bytes:
    """Decode IA16 texture (type 9) - 8-bit intensity + 8-bit alpha."""
    expected = width * height * 2
    if len(data) < expected:
        raise ValueError(f"IA16 data too short: {len(data)} < {expected}")
    
    out = bytearray(width * height * 4)
    for i in range(width * height):
        offset = i * 2
        if swap:
            intensity = data[offset + 1]
            alpha = data[offset]
        else:
            intensity = data[offset]
            alpha = data[offset + 1]
        out[i * 4] = intensity
        out[i * 4 + 1] = intensity
        out[i * 4 + 2] = intensity
        out[i * 4 + 3] = alpha
    
    return bytes(out)


def decode_palette(data: bytes, format_type: int = 2, swap: bool = False) -> List[Tuple[int, int, int, int]]:
    """
    Decode a palette (TLUT) from raw data.
    
    Palettes are typically stored as RGBA16 (type 2).
    """
    if format_type != 2:
        raise ValueError(f"Unsupported palette format: {format_type}")
    
    num_colors = len(data) // 2
    palette = []
    for i in range(num_colors):
        offset = i * 2
        if swap:
            v = (data[offset + 1] << 8) | data[offset]
        else:
            v = (data[offset] << 8) | data[offset + 1]
        
        r = expand_5bit((v >> 11) & 0x1F)
        g = expand_5bit((v >> 6) & 0x1F)
        b = expand_5bit((v >> 1) & 0x1F)
        a = 255 if (v & 1) else 0
        palette.append((r, g, b, a))
    
    return palette


def decode_texture(texture_type: int, width: int, height: int, data: bytes, 
                   palette: Optional[List[Tuple[int, int, int, int]]] = None,
                   swap: bool = False,
                   palette_index: int = 0) -> bytes:
    """
    Decode a texture of any supported type.
    
    Args:
        texture_type: Texture format type (1-9)
        width: Texture width in pixels
        height: Texture height in pixels
        data: Raw texture data
        palette: Palette for CI4/CI8 textures (list of RGBA tuples)
        swap: Whether to byte-swap 16-bit values
        palette_index: CI4 palette bank selected by G_SETTILE
        
    Returns:
        Decoded RGBA8888 pixel data as bytes
    """
    if texture_type == 1:
        return decode_rgba32(data, width, height)
    elif texture_type == 2:
        return decode_rgba16(data, width, height, swap)
    elif texture_type == 3:
        if palette is None:
            raise ValueError("CI4 texture requires a palette")
        return decode_ci4(data, width, height, palette, palette_index)
    elif texture_type == 4:
        if palette is None:
            raise ValueError("CI8 texture requires a palette")
        return decode_ci8(data, width, height, palette)
    elif texture_type == 5:
        return decode_i4(data, width, height)
    elif texture_type == 6:
        return decode_i8(data, width, height)
    elif texture_type == 7:
        return decode_ia4(data, width, height)
    elif texture_type == 8:
        return decode_ia8(data, width, height)
    elif texture_type == 9:
        return decode_ia16(data, width, height, swap)
    else:
        raise ValueError(f"Unsupported texture type: {texture_type}")


TEXTURE_TAG = b"XETO"
RESOURCE_ID = b"\xef\xbe\xad\xde" * 2
TEX_FLAG_LOAD_AS_RAW = 1

# Bytes per pixel of each OTR texture type, used to scale replacement textures.
TEXTURE_BYTES_PER_PIXEL = {1: 4.0, 2: 2.0, 3: 0.5, 4: 1.0, 5: 0.5, 6: 1.0, 7: 0.5, 8: 1.0, 9: 2.0}


def texture_resource_header(version: int = 0, base: Optional[bytes] = None) -> bytes:
    """A 0x40-byte texture resource header: little-endian, ``XETO`` type tag."""
    if base is not None and len(base) >= 0x40 and base[4:8] == TEXTURE_TAG:
        header = bytearray(base[:0x40])
    else:
        header = bytearray(0x40)
        header[4:8] = TEXTURE_TAG
        header[0x0C:0x14] = RESOURCE_ID
    header[0] = 0
    struct.pack_into("<I", header, 8, version)
    return bytes(header)


def parse_texture_resource(data: bytes) -> Dict[str, Any]:
    """Read the type, size and pixel data of a version 0 or 1 texture resource."""
    if len(data) < 0x50 or data[4:8] != TEXTURE_TAG:
        raise ValueError("Not a texture resource")
    version = struct.unpack_from("<I", data, 8)[0]
    texture_type, width, height = struct.unpack_from("<III", data, 0x40)
    if version == 0:
        size = struct.unpack_from("<I", data, 0x4C)[0]
        return {"version": 0, "type": texture_type, "width": width, "height": height,
                "flags": 0, "data": data[0x50:0x50 + size]}
    flags, h_scale, v_scale, size = struct.unpack_from("<IffI", data, 0x4C)
    return {"version": version, "type": texture_type, "width": width, "height": height,
            "flags": flags, "h_byte_scale": h_scale, "v_pixel_scale": v_scale,
            "data": data[0x5C:0x5C + size]}


def encode_rgba32_resource(width: int, height: int, rgba_data: bytes) -> bytes:
    """Pack RGBA pixels as a plain RGBA32 texture resource (used for normal maps)."""
    if width <= 0 or height <= 0:
        raise ValueError("Texture dimensions must be positive")
    expected = width * height * 4
    if len(rgba_data) != expected:
        raise ValueError(f"RGBA32 data size mismatch: {len(rgba_data)} != {expected}")
    return (
        texture_resource_header(0)
        + struct.pack("<IIII", 1, width, height, expected)
        + rgba_data
    )


def replacement_scales(original_type: int, original_width: int, original_height: int,
                       width: int, height: int) -> Tuple[float, float]:
    """``HByteScale`` / ``VPixelScale`` for an RGBA32 image replacing an original texture.

    The game still loads the original number of bytes per row; these tell it how
    much larger each row and the image height really are.
    """
    if original_type not in TEXTURE_BYTES_PER_PIXEL:
        raise ValueError(f"Unsupported original texture type {original_type}")
    if min(original_width, original_height, width, height) <= 0:
        raise ValueError("Texture dimensions must be positive")
    original_row = original_width * TEXTURE_BYTES_PER_PIXEL[original_type]
    return (width * 4) / original_row, height / original_height


def encode_replacement_texture(original: bytes, width: int, height: int, rgba_data: bytes) -> bytes:
    """A full-colour (RGBA32) replacement for an original texture resource, any size."""
    info = parse_texture_resource(original)
    expected = width * height * 4
    if len(rgba_data) != expected:
        raise ValueError(f"RGBA32 data size mismatch: {len(rgba_data)} != {expected}")
    h_scale, v_scale = replacement_scales(
        info["type"], info["width"], info["height"], width, height
    )
    return (
        texture_resource_header(1, base=original)
        + struct.pack("<IIIIffI", 1, width, height, TEX_FLAG_LOAD_AS_RAW,
                      h_scale, v_scale, expected)
        + rgba_data
    )


def encode_new_texture(load_width: int, load_height: int, width: int, height: int,
                       rgba_data: bytes) -> bytes:
    """A brand-new full-colour texture that display lists load as RGBA16 ``load_width`` x ``load_height``."""
    original = (
        texture_resource_header(0)
        + struct.pack("<IIII", 2, load_width, load_height, load_width * load_height * 2)
    )
    return encode_replacement_texture(original, width, height, rgba_data)


def write_png_rgba(path: str, width: int, height: int, rgba_data: bytes):
    """
    Write RGBA8888 pixel data as a PNG file.
    
    Args:
        path: Output file path
        width: Image width
        height: Image height
        rgba_data: Raw RGBA8888 pixel data (4 bytes per pixel)
    """
    raw = b''.join(
        b'\x00' + rgba_data[y * width * 4:(y + 1) * width * 4]
        for y in range(height)
    )
    
    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        return (struct.pack('>I', len(data)) + chunk_type + data + 
                struct.pack('>I', zlib.crc32(chunk_type + data) & 0xFFFFFFFF))
    
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(png_chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)))
        f.write(png_chunk(b'IDAT', zlib.compress(raw, 9)))
        f.write(png_chunk(b'IEND', b''))


class TextureDecoder:
    """
    High-level texture decoder that handles palettes and multiple textures.
    
    Usage:
        decoder = TextureDecoder(swap=False)
        decoder.load_palette(tlut_name, tlut_data)
        rgba = decoder.decode(tex_name, tex_type, width, height, tex_data)
    """
    
    def __init__(self, swap: bool = False):
        self.swap = swap
        self.palettes: Dict[str, List[Tuple[int, int, int, int]]] = {}
    
    def load_palette(self, name: str, data: bytes, format_type: int = 2):
        """Load a palette (TLUT) by name."""
        self.palettes[name] = decode_palette(data, format_type, self.swap)
    
    def load_palette_from_tlut(self, name: str, tlut_data: bytes, tlut_type: int = 2):
        """Load palette from TLUT entry data (with 0x40 header)."""
        payload = tlut_data[0x40:] if len(tlut_data) > 0x40 else tlut_data
        self.load_palette(name, payload, tlut_type)
    
    def decode(self, texture_type: int, width: int, height: int,
               data: bytes, palette_name: Optional[str] = None,
               palette_index: int = 0) -> bytes:
        """Decode a texture, automatically using loaded palette if needed."""
        palette = None
        if palette_name and palette_name in self.palettes:
            palette = self.palettes[palette_name]
        elif texture_type in (3, 4) and self.palettes:
            palette = next(iter(self.palettes.values()))
        
        return decode_texture(
            texture_type, width, height, data, palette, self.swap, palette_index
        )
    
    def decode_from_entry(
        self,
        entry_data: bytes,
        palette_name: Optional[str] = None,
        palette_index: int = 0,
    ) -> Tuple[int, int, int, bytes]:
        """
        Decode texture from full OTR entry (with header).
        
        Returns:
            (texture_type, width, height, rgba_data)
        """
        if len(entry_data) < 0x40:
            raise ValueError("Entry data too short for header")
        
        tex_type, width, height, size = struct.unpack_from("<IIII", entry_data, 0x40)
        payload = entry_data[0x50:0x50 + size] if len(entry_data) > 0x50 else entry_data[0x40:]
        
        rgba = self.decode(
            tex_type, width, height, payload, palette_name, palette_index
        )
        return tex_type, width, height, rgba
    
    def save_png(self, path: str, width: int, height: int, rgba_data: bytes):
        """Save decoded texture as PNG."""
        write_png_rgba(path, width, height, rgba_data)


if __name__ == "__main__":
    # Quick test
    print("Texture codec module loaded")
    print(f"Supported formats: {list(TEXTURE_FORMAT_NAMES.values())}")
    
    # Test RGBA16 decode
    test_rgba16 = bytes([0xFF, 0x7F])  # Max red, green, blue, alpha=1
    result = decode_rgba16(test_rgba16, 1, 1)
    print(f"RGBA16 decode test: {result.hex()}")
    
    # Test palette decode
    test_palette = bytes([0xFF, 0x7F] * 16)  # 16 colors
    pal = decode_palette(test_palette)
    print(f"Palette decode test: {len(pal)} colors, first={pal[0]}")