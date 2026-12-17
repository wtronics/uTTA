#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Module Name:    rc_circuit_representation.py
Description:    Provides functions to draw Cauer and Foster thermal RC network schematics using Schemdraw and Matplotlib.

Author:         wtronics
Email:          169440509+wtronics@users.noreply.github.com
Date:           26.07.2026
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
import matplotlib.pyplot as plt
import schemdraw
import schemdraw.elements as elm
from matplotlib.figure import Figure
from quantiphy import Quantity


def _estimate_stage_unit(RValues: list[float], CValues: list[float], base_unit: float = 4.2) -> float:
    """Computes an adaptive Schemdraw stage length based on formatted label width.

    Args:
        RValues (list[float]): Thermal resistance values in K/W.
        CValues (list[float]): Thermal capacitance values in Ws/K.
        base_unit (float): Minimum drawing unit length.

    Returns:
        float: Adjusted stage length to prevent horizontal text overlap.
    """
    max_label_len = 0
    for r_val in RValues:
        label_txt = f"{Quantity(r_val)} K/W"
        max_label_len = max(max_label_len, len(label_txt))
    for c_val in CValues:
        label_txt = f"{Quantity(c_val)} Ws/K"
        max_label_len = max(max_label_len, len(label_txt))

    extra_unit = max(0.0, (max_label_len - 10) * 0.22)
    return min(6.6, base_unit + extra_unit)


def draw_cauer_rc_network(num_elements: int, RValues: list[float], CValues: list[float]) -> Figure:
    """Renders a Cauer-type thermal RC network diagram using Schemdraw.

    Args:
        num_elements (int): Number of ladder stages to draw.
        RValues (list[float]): Thermal resistance values (K/W).
        CValues (list[float]): Thermal capacitance values (Ws/K).

    Returns:
        Figure: Matplotlib figure containing the generated schematic.
    """
    # Prevent GUI pop-ups during rendering
    plt.ioff()

    stage_unit = _estimate_stage_unit(RValues, CValues, base_unit=4.4)
    d = schemdraw.Drawing(backend="matplotlib")
    d.config(unit=stage_unit, fontsize=9)

    p_src = d.add(elm.SourceI().down().reverse().label("P_th", loc="top"))
    d += elm.Ground()

    d.add(elm.Line().right().at(p_src.start).length(stage_unit * 0.7))
    d += elm.Dot().label("T_J", loc="top")

    for i in range(num_elements):
        r_name = f"R_th,{i+1}"
        c_name = f"C_th,{i+1}"
        node_name = f"T_th,{i+1}"

        # Place Cauer capacitor component name and value to the right of the vertical capacitor
        if i < len(CValues):
            c_label = f"{c_name}\n{Quantity(CValues[i])} Ws/K"
        else:
            c_label = c_name

        c_elem = d.add(
            elm.Capacitor()
            .down()
            .length(stage_unit * 0.95)
            .label(c_label, loc="right", ofst=0.2, halign="left")
        )
        d.add(elm.Ground())

        r_elem_spec = elm.ResistorIEC().right().at(c_elem.start).length(stage_unit).label(r_name, loc="top")
        if i < len(RValues):
            r_val_str = f"{Quantity(RValues[i])} K/W"
            r_elem_spec = r_elem_spec.label(r_val_str, loc="bottom")

        r_elem = d.add(r_elem_spec)

        if i < num_elements - 1:
            d.add(elm.Dot().at(r_elem.end).label(node_name, loc="top"))

    d.add(elm.Label().label("T_amb", loc="top"))
    d.add(elm.Line().down().length(stage_unit * 0.95))
    d.add(elm.Ground())

    # Render figure without blocking GUI
    res = d.draw(show=False)
    fig: Figure = res.fig  # type: ignore
    return fig


def draw_foster_rc_network(num_elements: int, RValues: list[float], CValues: list[float]) -> Figure:
    """Renders a Foster-type thermal RC network diagram using Schemdraw.

    Args:
        num_elements (int): Number of series RC stages to draw.
        RValues (list[float]): Thermal resistance values (K/W).
        CValues (list[float]): Thermal capacitance values (Ws/K).

    Returns:
        Figure: Matplotlib figure containing the generated schematic.
    """
    # Prevent GUI pop-ups during rendering
    plt.ioff()

    stage_unit = _estimate_stage_unit(RValues, CValues, base_unit=4.0)
    branch_drop = stage_unit * 0.95
    d = schemdraw.Drawing(backend="matplotlib")
    d.config(unit=stage_unit, fontsize=9)

    p_src = d.add(elm.SourceI().down().reverse().label("P_th", loc="top"))
    d.add(elm.Line().down().length(branch_drop * 0.5))
    d += elm.Ground()

    d.add(elm.Line().right().at(p_src.start).length(stage_unit * 0.7))
    d.add(elm.Dot().label("T_J", loc="top"))

    for i in range(num_elements):
        r_name = f"R_th,{i+1}"
        c_name = f"C_th,{i+1}"

        r_elem_spec = elm.ResistorIEC().right().length(stage_unit).label(r_name, loc="top")
        if i < len(RValues):
            r_val_str = f"{Quantity(RValues[i])} K/W"
            r_elem_spec = r_elem_spec.label(r_val_str, loc="bottom")

        r_elem = d.add(r_elem_spec)

        if i < num_elements - 1:
            d.add(elm.Dot().label(f"T_th,{i+1}", loc="top"))

        d.add(elm.Line().down().at(r_elem.start).length(branch_drop))

        c_elem_spec = elm.Capacitor().right().length(stage_unit).label(c_name, loc="top")
        if i < len(CValues):
            c_val_str = f"{Quantity(CValues[i])} Ws/K"
            c_elem_spec = c_elem_spec.label(c_val_str, loc="bottom")

        d.add(c_elem_spec)

        d.add(elm.Dot())
        d.here = (d.here[0], d.here[1] + branch_drop)

    d.add(elm.Line().down().length(branch_drop * 1.35))
    d += elm.Ground()

    # Render figure without blocking GUI
    res = d.draw(show=False)
    fig: Figure = res.fig  # type: ignore
    return fig
