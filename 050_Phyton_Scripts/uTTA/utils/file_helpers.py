#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    file_helpers.py
Description:    Provide basic file selection and path splitting functions to all other modules 

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           30.11.2026
Version:        $VERSION$

--------------------------------------------------------------------------
License:
Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International
(CC BY-NC-SA 4.0)

You are free to share and adapt this material under the following terms:
- Attribution: You must give appropriate credit.
- NonCommercial: You may not use the material for commercial purposes.
- ShareAlike: You must distribute your contributions under the same license.

The full license text can be found at:
https://creativecommons.org/licenses/by-nc-sa/4.0/
--------------------------------------------------------------------------
"""

import tkinter.filedialog as fd
import os
from pathlib import Path

def select_file(heading: str, file_filter: tuple):
 
    filename = fd.askopenfilename(
        title=heading,
        initialdir=os.path.realpath(__file__),
        filetypes=file_filter
    )
    return filename


def split_file_path(file_path: str | Path) -> tuple[str, str, str]:
    """Splits a file path into its directory, stem name, and file extension.

    Args:
        file_path (str | Path): Input file path to split.

    Returns:
        tuple[str, str, str]: A tuple containing `(directory, stem, suffix)`.
    """
    # Convert input into a Path object for consistent path handling
    path_obj = Path(file_path)

    # Extract directory, filename without extension, and extension with leading dot
    directory = str(path_obj.parent)
    stem = path_obj.stem
    suffix = path_obj.suffix

    return directory, stem, suffix


def resolve_ini_path(gui_name: str | Path) -> Path:
    """Resolves the INI file path by replacing the suffix of the given path.

    Args:
        gui_name (str | Path): Source file or GUI path.

    Returns:
        Path: Target INI path with `.ini` extension.
    """
    # Replace original extension cleanly with .ini using pathlib
    return Path(gui_name).with_suffix(".ini")
