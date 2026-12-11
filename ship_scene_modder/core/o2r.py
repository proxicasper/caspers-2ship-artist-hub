"""
High-level .o2r (ZIP) archive reader/writer with atomic staging.

.o2r archives are standard ZIP files containing binary libultraship/OTR resources.
Each entry has a 0x40-byte (or 0x48-byte) header followed by payload data.
Asset paths are referenced by CRC64 hashes (see core/crc64.py).
"""

import zipfile
import struct
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union, BinaryIO, Iterator
from collections.abc import Mapping

from .crc64 import crc64


# Standard OTR entry header size
OTR_HEADER_SIZE = 0x40
OTR_HEADER_SIZE_EXTENDED = 0x48

# Common asset type identifiers
ASSET_TYPE_VTX = 0x19
ASSET_TYPE_TEX = 0x20
ASSET_TYPE_DL = 0x31  # Display list (CALL)
ASSET_TYPE_DL_ROOT = 0x35  # Display list root (CALL)
ASSET_TYPE_DL_VTX_LOAD = 0x32  # Vertex load
ASSET_TYPE_DL_TRI1 = 0x05
ASSET_TYPE_DL_TRI2 = 0x06
ASSET_TYPE_DL_TRI3 = 0x07
ASSET_TYPE_DL_END = 0xDF
ASSET_TYPE_DL_MTX_PUSH = 0xDA
ASSET_TYPE_DL_MTX_POP = 0xD8


class O2REntry:
    """Represents a single entry in an .o2r archive."""
    
    def __init__(self, name: str, data: bytes):
        self.name = name
        self.data = data
        self._header_parsed = False
        self._header_type = 0
        self._header_size = 0
        self._payload_offset = OTR_HEADER_SIZE
    
    @property
    def header_type(self) -> int:
        """Get the asset type from the header."""
        if not self._header_parsed:
            self._parse_header()
        return self._header_type
    
    @property
    def payload(self) -> bytes:
        """Get the payload data (after header)."""
        if not self._header_parsed:
            self._parse_header()
        return self.data[self._payload_offset:]
    
    def _parse_header(self):
        """Parse the OTR header."""
        if len(self.data) >= OTR_HEADER_SIZE:
            # Standard header: 4 bytes type, 4 bytes size, rest padding
            self._header_type, self._header_size = struct.unpack_from("<II", self.data, 0)
            # Check if extended header (0x48 bytes)
            if len(self.data) >= OTR_HEADER_SIZE_EXTENDED:
                # Could have additional fields at offset 0x40
                pass
            self._payload_offset = OTR_HEADER_SIZE
        self._header_parsed = True
    
    def __repr__(self) -> str:
        return f"O2REntry(name={self.name!r}, type=0x{self.header_type:02X}, size={len(self.data)})"


class O2RArchive:
    """
    High-level interface for reading and writing .o2r archives.
    
    Provides:
    - Memory-efficient streaming access to entries
    - CRC64-based path lookup (matching game engine)
    - Atomic write operations with staging
    - Scene/object filtering helpers
    """
    
    def __init__(self, path: Union[str, Path], mode: str = 'r'):
        """
        Initialize O2R archive.
        
        Args:
            path: Path to .o2r file
            mode: 'r' for read, 'w' for write (creates new), 'a' for append
        """
        self.path = Path(path)
        self.mode = mode
        self._zip: Optional[zipfile.ZipFile] = None
        self._entries: Dict[str, O2REntry] = {}
        self._name_to_crc: Dict[str, int] = {}
        self._crc_to_name: Dict[int, str] = {}
        self._loaded = False
        
        if mode == 'r':
            self._open_read()
        elif mode in ('w', 'a'):
            self._open_write()
        else:
            raise ValueError(f"Invalid mode: {mode}")
    
    def _open_read(self):
        """Open archive for reading."""
        self._zip = zipfile.ZipFile(self.path, 'r')
        self._load_index()
    
    def _open_write(self):
        """Open archive for writing (staging in memory)."""
        self._zip = None
        self._staged_entries: Dict[str, bytes] = {}
    
    def _load_index(self):
        """Load the archive index and build CRC64 mappings."""
        if not self._zip:
            return
        
        for name in self._zip.namelist():
            crc = crc64(name)
            self._name_to_crc[name] = crc
            self._crc_to_name[crc] = name
        
        self._loaded = True
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
    
    def close(self):
        """Close the archive."""
        if self._zip:
            self._zip.close()
            self._zip = None
    
    @property
    def names(self) -> List[str]:
        """Get list of all entry names in the archive."""
        if self.mode == 'r' and self._zip:
            return self._zip.namelist()
        elif self.mode in ('w', 'a'):
            return list(self._staged_entries.keys())
        return []
    
    def has_entry(self, name: str) -> bool:
        """Check if an entry exists."""
        if self.mode == 'r':
            return name in self._name_to_crc
        return name in self._staged_entries
    
    def get_entry(self, name: str) -> Optional[O2REntry]:
        """Get an entry by name (read mode only)."""
        if self.mode != 'r' or not self._zip:
            return None
        
        if name in self._entries:
            return self._entries[name]
        
        if name not in self._zip.namelist():
            return None
        
        data = self._zip.read(name)
        entry = O2REntry(name, data)
        self._entries[name] = entry
        return entry
    
    def get_entry_by_crc(self, crc: int) -> Optional[O2REntry]:
        """Get an entry by CRC64 hash."""
        name = self._crc_to_name.get(crc)
        if name:
            return self.get_entry(name)
        return None
    
    def read_entry(self, name: str) -> Optional[bytes]:
        """Read raw entry data."""
        entry = self.get_entry(name)
        return entry.data if entry else None
    
    def read_payload(self, name: str) -> Optional[bytes]:
        """Read entry payload (without header)."""
        entry = self.get_entry(name)
        return entry.payload if entry else None
    
    def iter_entries(self, prefix: str = "") -> Iterator[Tuple[str, O2REntry]]:
        """Iterate over entries, optionally filtered by prefix."""
        if self.mode == 'r' and self._zip:
            for name in self._zip.namelist():
                if name.startswith(prefix):
                    entry = self.get_entry(name)
                    if entry:
                        yield name, entry
        elif self.mode in ('w', 'a'):
            for name, data in self._staged_entries.items():
                if name.startswith(prefix):
                    yield name, O2REntry(name, data)
    
    def find_entries(self, pattern: str) -> List[str]:
        """Find entries matching a substring pattern."""
        return [name for name in self.names if pattern in name]
    
    def find_entries_by_prefix(self, prefix: str) -> List[str]:
        """Find entries starting with a prefix."""
        return [name for name in self.names if name.startswith(prefix)]
    
    def get_scene_files(self, scene: str, folder: str = "scenes/nonmq") -> List[str]:
        """Get all files for a specific scene."""
        prefix = f"{folder}/{scene}/"
        return self.find_entries_by_prefix(prefix)
    
    def get_object_files(self, obj: str, folder: str = "objects") -> List[str]:
        """Get all files for a specific object."""
        prefix = f"{folder}/{obj}/"
        return self.find_entries_by_prefix(prefix)
    
    def write_entry(self, name: str, data: bytes):
        """Stage an entry for writing (write/append mode)."""
        if self.mode not in ('w', 'a'):
            raise RuntimeError("Archive not opened for writing")
        self._staged_entries[name] = data
    
    def write_payload(self, name: str, payload: bytes, asset_type: int, 
                      header_size: int = OTR_HEADER_SIZE):
        """Stage an entry with automatic header construction."""
        if self.mode not in ('w', 'a'):
            raise RuntimeError("Archive not opened for writing")
        
        header = struct.pack("<II", asset_type, len(payload))
        header += b'\x00' * (header_size - 8)
        self._staged_entries[name] = header + payload
    
    def save(self, target_path: Optional[Union[str, Path]] = None, 
             compression: int = zipfile.ZIP_STORED):
        """
        Save the archive atomically.
        
        Args:
            target_path: Output path (defaults to self.path)
            compression: ZIP compression method
        """
        if self.mode not in ('w', 'a'):
            raise RuntimeError("Archive not opened for writing")
        
        target = Path(target_path) if target_path else self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        
        # Write to temporary file first, then atomic rename
        temp_path = target.with_suffix(target.suffix + '.tmp')
        
        with zipfile.ZipFile(temp_path, 'w', compression) as zf:
            for name, data in self._staged_entries.items():
                zf.writestr(name, data)
        
        # Atomic replace
        temp_path.replace(target)
    
    @classmethod
    def create_mod_archive(cls, base_archive: 'O2RArchive', 
                           modifications: Dict[str, bytes],
                           output_path: Union[str, Path]) -> 'O2RArchive':
        """
        Create a mod archive by copying base and applying modifications.
        
        This is the standard pattern for 2Ship2Harkinian mods:
        - Mod archives overlay on top of the base mm.o2r
        - Only modified entries need to be in the mod archive
        
        Args:
            base_archive: Source O2RArchive (read mode)
            modifications: Dict of name -> new data for changed entries
            output_path: Path for the new mod archive
            
        Returns:
            New O2RArchive in write mode with modifications applied
        """
        mod = cls(output_path, 'w')
        
        # Copy all base entries that aren't being modified
        for name in base_archive.names:
            if name not in modifications:
                data = base_archive.read_entry(name)
                if data:
                    mod.write_entry(name, data)
        
        # Apply modifications
        for name, data in modifications.items():
            mod.write_entry(name, data)
        
        return mod


def open_o2r(path: Union[str, Path], mode: str = 'r') -> O2RArchive:
    """Convenience function to open an O2R archive."""
    return O2RArchive(path, mode)


if __name__ == "__main__":
    # Quick test
    import sys
    if len(sys.argv) > 1:
        with open_o2r(sys.argv[1], 'r') as archive:
            print(f"Archive: {archive.path}")
            print(f"Entries: {len(archive.names)}")
            for name in archive.names[:10]:
                entry = archive.get_entry(name)
                print(f"  {name}: type=0x{entry.header_type:02X}, size={len(entry.data)}")
            if len(archive.names) > 10:
                print(f"  ... and {len(archive.names) - 10} more")