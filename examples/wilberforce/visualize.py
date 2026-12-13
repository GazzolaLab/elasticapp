"""Record the benchmark release in Elastica++ and render it with Matplotlib/FFmpeg."""

import argparse
import os
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import numpy as np
from matplotlib import animation, font_manager
from matplotlib import pyplot as plt
from matplotlib.colors import to_rgb
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

# Loaded pose from independent static force and torque balance at 272 elements.
EQ_Z, EQ_PHI = 0.0054126892718480354, 0.009193283184007051
INERTIA = 5.4445089428004564e-5
AMPLIFICATION = 80
FPS = 30
DURATION = 2.4
ELEMENTS = 272
WIRE_RADIUS = 0.005
BODY_RADIUS = np.sqrt(2 * INERTIA / 0.03)  # uniform disk with the modeled m and J


def record(build):
    subprocess.run(
        ["cmake", "--build", str(build), "--target", "example_wilberforce"], check=True
    )
    work = build / "wilberforce_animation"
    work.mkdir(exist_ok=True)

    def simulate(name, z, duration):
        trace, nodes = (work / f"{name}_{suffix}.csv" for suffix in ("body", "nodes"))
        subprocess.run(
            [
                build / "bin/example_wilberforce",
                str(z),
                str(EQ_PHI),
                str(INERTIA),
                str(duration),
                trace,
                str(ELEMENTS),
                "5e-7",
                nodes,
            ],
            check=True,
        )
        sample = np.loadtxt(nodes, delimiter=",", skiprows=1).reshape(
            -1, ELEMENTS + 1, 5
        )
        np.testing.assert_array_equal(
            sample[:, :, 1], np.tile(np.arange(ELEMENTS + 1), (len(sample), 1))
        )
        body = np.loadtxt(trace, delimiter=",", skiprows=1, ndmin=2)[::5]
        np.testing.assert_allclose(
            sample[:, :, 0], np.broadcast_to(body[:, :1], sample.shape[:2])
        )
        return body, sample[:, :, 2:]

    _, equilibrium = simulate("equilibrium", EQ_Z, 0.0)
    body, nodes = simulate("release", EQ_Z + 0.0001, DURATION)
    return equilibrium[0], body[::4], nodes[::4]


def magnify(nodes, equilibrium):
    # Scale radial, angular and axial changes about the loaded shape. This
    # preserves the circular path of the weld on the rotating disk.
    r = np.linalg.norm(nodes[:, :, :2], axis=2)
    r0 = np.linalg.norm(equilibrium[:, :2], axis=1)
    a = np.arctan2(nodes[:, :, 1], nodes[:, :, 0])
    a0 = np.arctan2(equilibrium[:, 1], equilibrium[:, 0])
    angle = a0 + AMPLIFICATION * np.angle(np.exp(1j * (a - a0)))
    radius = r0 + AMPLIFICATION * (r - r0)
    z = equilibrium[:, 2] + AMPLIFICATION * (nodes[:, :, 2] - equilibrium[:, 2])
    return np.stack([radius * np.cos(angle), radius * np.sin(angle), -z], axis=-1)


def tube(centerline):
    tangent = np.gradient(centerline, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1)[:, None]
    normal = centerline.copy()
    normal[:, 2] = 0.0
    normal -= (normal * tangent).sum(axis=1)[:, None] * tangent
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    theta = np.linspace(0.0, 2 * np.pi, 11)
    surface_normals = (
        np.cos(theta)[None, :, None] * normal[:, None]
        + np.sin(theta)[None, :, None] * np.cross(tangent, normal)[:, None]
    )
    rings = centerline[:, None] + WIRE_RADIUS * surface_normals
    faces = np.stack(
        [rings[:-1, :-1], rings[1:, :-1], rings[1:, 1:], rings[:-1, 1:]], axis=2
    )
    light = np.array([-0.45, 0.45, 0.77])
    shade = 0.72 + 0.28 * (surface_normals[:-1, :-1] @ light)
    colors = shade.reshape(-1, 1) * np.array(to_rgb("#337fa3"))
    return faces.reshape(-1, 4, 3), colors


def disk(ax, radius, width, color):
    # One polygon collection keeps the top, edge and orientation stripe together.
    count = 64
    surface = Poly3DCollection([], linewidths=0, antialiased=False)
    ax.add_collection3d(surface)
    angles = np.arange(count + 1) * 2 * np.pi / count

    def pose(x, y, z, phi):
        a = angles + phi
        upper = np.column_stack(
            [x + radius * np.cos(a), y + radius * np.sin(a), np.full_like(a, z)]
        )
        lower = upper - [0, 0, width]
        sides = np.stack([upper[:-1], lower[:-1], lower[1:], upper[1:]], axis=1)
        triangles = np.stack(
            [upper[:-1], upper[1:], np.tile([x, y, z], (count, 1))], axis=1
        )
        colors = np.tile(to_rgb(color), (count, 1))
        if width > 0.005:
            colors[count // 2 - 1 : count // 2 + 1] = to_rgb("#e8ab56")
        side_colors = colors * (0.65 + 0.18 * np.cos(a[:-1] - 2.3))[:, None]
        surface.set_verts([*sides, *triangles])
        surface.set_facecolor(np.vstack([side_colors, colors]))

    return pose


def render(output, equilibrium, body, nodes):
    if font := os.getenv("TIMES_NEW_ROMAN_TTF"):
        font_manager.fontManager.addfont(font)
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "DejaVu Serif"],
            "font.size": 12,
            "xtick.direction": "in",
            "ytick.direction": "in",
        }
    )
    t, z, phi = body[:, :3].T
    dz, dphi = z - EQ_Z, phi - EQ_PHI
    centers = magnify(nodes, equilibrium)
    fig = plt.figure(figsize=(10, 5.5), facecolor="white")
    fig.text(0.055, 0.92, "Wilberforce pendulum", fontsize=22)
    fig.text(
        0.055, 0.865, "Elastica++   ·   8.5 turns   ·   272 elements", color="#43535c"
    )
    ax = fig.add_axes([0.01, 0.12, 0.49, 0.73], projection="3d", proj_type="ortho")
    ax.set(xlim=(-0.064, 0.064), ylim=(-0.064, 0.064), zlim=(-0.145, 0.016))
    ax.set_box_aspect((0.128, 0.128, 0.161))
    ax.view_init(elev=16, azim=148)
    ax.set_axis_off()
    disk(ax, 0.014, 0.004, "#9aa8b0")(0.03, 0.0, 0.005, 0.0)
    spring = Poly3DCollection([], linewidths=0, antialiased=False)
    ax.add_collection3d(spring)
    body_pose = disk(ax, BODY_RADIUS, 0.009, "#535e6c")
    fig.text(
        0.255,
        0.093,
        "3D motion ×80 relative to loaded equilibrium",
        ha="center",
        fontsize=11,
    )
    fig.text(
        0.255,
        0.053,
        "Gold stripe tracks body rotation",
        ha="center",
        fontsize=10,
        color="#43535c",
    )

    curves = []
    for y, label, values, color in [
        (0.57, "Axial displacement (mm)", 1e3 * dz, "#246782"),
        (0.23, "Axial rotation (mrad)", 1e3 * dphi, "#a7512a"),
    ]:
        panel = fig.add_axes([0.56, y, 0.392, 0.205])
        panel.set_title(label, loc="left", fontsize=13, pad=6)
        panel.plot(t, values, color=color, alpha=0.25)
        (line,) = panel.plot([], [], color=color, lw=1.6)
        (point,) = panel.plot([], [], "o", color=color, ms=4)
        panel.set_xlim(0, t[-1])
        panel.set_ylim(-1.13 * np.max(abs(values)), 1.13 * np.max(abs(values)))
        panel.set_xticks(np.linspace(0, DURATION, 5))
        panel.tick_params(top=True, right=True, labelsize=10, labelbottom=y < 0.5)
        panel.axhline(0, color="#aab3b8", lw=0.5)
        if y < 0.5:
            panel.set_xlabel("Time after release (s)")
        curves.append((line, point, values))
    clock = fig.text(0.952, 0.879, "", ha="right", fontsize=14)
    fig.text(
        0.952,
        0.052,
        "Playback: 1 s of video = 0.120 s of simulation",
        ha="right",
        fontsize=10,
        color="#43535c",
    )

    def draw(i):
        faces, colors = tube(centers[i])
        spring.set_verts(faces)
        spring.set_facecolor(colors)
        body_pose(0.0, 0.0, centers[i, -1, 2], EQ_PHI + AMPLIFICATION * dphi[i])
        for line, point, values in curves:
            line.set_data(t[: i + 1], values[: i + 1])
            point.set_data([t[i]], [values[i]])
        clock.set_text(f"t = {t[i]:.3f} s")

    movie = animation.FuncAnimation(fig, draw, frames=len(t), blit=False)
    movie.save(
        output,
        dpi=100,
        writer=animation.FFMpegWriter(
            fps=FPS,
            codec="libx264",
            extra_args=["-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
        ),
    )
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="Examples-enabled Elastica++ build")
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).with_name("wilberforce.mp4")
    )
    args = parser.parse_args()
    render(args.output, *record(args.build.resolve()))
