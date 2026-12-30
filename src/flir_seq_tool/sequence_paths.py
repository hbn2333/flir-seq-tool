"""Supported sequence filenames, shared by the desktop and in-window pickers."""

TEMPERATURE_SEQUENCE_SUFFIX = ".tseq"
SEQUENCE_SUFFIXES = (".seq", TEMPERATURE_SEQUENCE_SUFFIX)
TEMPERATURE_SEQUENCE_FILETYPE = ("Cropped temperature sequence", f"*{TEMPERATURE_SEQUENCE_SUFFIX}")
SEQUENCE_FILETYPES = (
    ("Thermal sequences", tuple(f"*{suffix}" for suffix in SEQUENCE_SUFFIXES)),
    ("FLIR SEQ", "*.seq"),
    TEMPERATURE_SEQUENCE_FILETYPE,
)
