"""Compressed streams for the tests of the readers of .gz files (publish_check, the raw download of the explorer): a damaged gzip
stream and the bytes of an archive or of a stream of another compressor that hold a text."""
import bz2
import gzip
import io
import lzma
import tarfile
import zipfile
import zlib

KINDS = ("tar", "zip", "bz2", "xz")  # what a gzip file may hold besides text, each a content that gitleaks passes over


def damaged_stream(whole):
    """The first copy of a gzip stream with one byte past its header inverted that gzip cannot open (zlib.error), or None."""
    return next((data for data in (_flipped(whole, k) for k in range(10, len(whole) - 8)) if _raises_zlib_error(data)), None)


def archive_of(kind, text):
    """The bytes of a tar archive, a deflated zip archive, a bz2 stream or an xz stream of KINDS that hold the bytes text, an archive
    as its member inner.txt."""
    if kind in ("bz2", "xz"):
        return {"bz2": bz2.compress, "xz": lzma.compress}[kind](text)
    buffer = io.BytesIO()
    if kind == "tar":
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            member = tarfile.TarInfo("inner.txt")
            member.size = len(text)
            archive.addfile(member, io.BytesIO(text))
    else:
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("inner.txt", text)
    return buffer.getvalue()


def _flipped(data, k):
    return data[:k] + bytes([data[k] ^ 0xFF]) + data[k + 1:]


def _raises_zlib_error(data):
    try:
        gzip.decompress(data)
    except zlib.error:
        return True
    except (OSError, EOFError):
        pass
    return False
