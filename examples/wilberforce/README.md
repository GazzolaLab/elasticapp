# Wilberforce pendulum

A 8.5-turn helical Cosserat spring suspends a 30 g body. Its guide permits
downward translation and rotation about the vertical axis. The upper end is
clamped and the lower end is welded to the body at the 30 mm coil radius.
The unloaded axial span is 120 mm, giving a pitch of 14.1 mm per turn.
The axial torque includes both the end couple and the moment of the weld force.

With an examples-enabled Release build, run the 272-element spring from rest
with a 0.1 mm displacement below its loaded equilibrium:

```sh
cmake --build build --target example_wilberforce
build/bin/example_wilberforce 0.005512689271848036 0.009193283184007051 \
    5.4445089428004564e-5 2.4 body.csv 272 5e-7 centerline.csv
```

Arguments are held displacement (m), held rotation (rad), body polar inertia
(kg m²), release duration (s), and body CSV path. Optional trailing arguments
are element count (default 272), time step (default 5e-7 s), and centerline CSV
path. Displacement and rotation are relative to the unloaded spring. The
example ramps to the specified pose and damps internal motion for 0.3 s before
release. A zero release duration records just the held state and its reactions.

The body CSV records position, rotation, rod reactions (N and N m), and energy
terms (J) every 0.2 ms. Reactions come from the most recent force evaluation.
The optional centerline CSV records the node coordinates (m) every 1 ms.

To render the 272-element release using NumPy, Matplotlib and FFmpeg:

```sh
python examples/wilberforce/visualize.py build --output wilberforce.mp4
```

The 3D view magnifies the motion about loaded equilibrium by 80×. The
displacement and rotation traces use physical amplitudes.
