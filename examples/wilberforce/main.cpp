// A helical Cosserat spring welded to an axially guided rigid body.
// z increases downward. SI units. Arguments specify the held pose before
// release.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <elastica/Simulator/Materials.hpp>
#include <elastica/Simulator/Simulator.hpp>
#include <elastica/Systems/CosseratRods.hpp>
#include <elastica/Systems/CosseratRods/Utility/Energy.hpp>
#include <elastica/Time/Time.hpp>
#include <elastica/Utilities/Get.hpp>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>

namespace {
  namespace e = elastica;
  using e::Rot3;
  using e::Vec3;
  constexpr double coil_radius = 0.03;
  constexpr double spring_height = 0.12;
  constexpr double turns = 8.5;
  constexpr double mass = 0.03;
  constexpr double gravity = 9.81;
  constexpr double sample_interval = 0.0002;

  Vec3 helix_position(std::size_t i, std::size_t n) {
    double a = 2 * M_PI * turns * i / n;
    return {coil_radius * std::cos(a), coil_radius * std::sin(a),
            spring_height * i / n};
  }

  Rot3 helix_frame(std::size_t i, std::size_t n) {
    double a = 2 * M_PI * turns * (i + .5) / n;
    Vec3 radial{std::cos(a), std::sin(a), 0.};
    Vec3 tangent =
        blaze::normalize(Vec3(helix_position(i + 1, n) - helix_position(i, n)));
    Vec3 binormal = blaze::cross(tangent, radial);
    return {{radial[0], radial[1], radial[2]},
            {binormal[0], binormal[1], binormal[2]},
            {tangent[0], tangent[1], tangent[2]}};
  }

  void run(int argc, char** argv) {
    if (argc < 6 || argc > 9)
      throw std::runtime_error(
          "usage: example_wilberforce z phi inertia duration output [elements "
          "[dt [centerline_csv]]]");
    double held_z = std::stod(argv[1]), held_phi = std::stod(argv[2]);
    double inertia = std::stod(argv[3]), duration = std::stod(argv[4]);
    if (!std::isfinite(held_z) || !std::isfinite(held_phi) ||
        !std::isfinite(inertia) || !std::isfinite(duration) ||
        !(inertia > 0.) || duration < 0.)
      throw std::invalid_argument(
          "Expected finite inputs, positive polar inertia and nonnegative "
          "duration");
    const auto elements = argc >= 7 ? std::stoll(argv[6]) : 272;
    if (elements < 6)
      throw std::invalid_argument("Expected at least six spring elements");
    const auto n = static_cast<std::size_t>(elements);
    const double dt = argc >= 8 ? std::stod(argv[7]) : 5e-7;
    if (!(dt > 0. && dt <= sample_interval) ||
        std::max(.3, duration) / dt >=
            static_cast<double>(std::numeric_limits<long long>::max()))
      throw std::invalid_argument(
          "Expected a representable step count and 0 < dt <= 0.0002 s");
    const auto stride = std::llround(sample_interval / dt);
    if (std::abs(stride * dt - sample_interval) > 1e-15)
      throw std::invalid_argument(
          "The time step must divide the 0.2 ms sampling interval");
    std::function<Vec3(std::size_t)> position_at = [n](auto i) {
      return helix_position(i, n);
    };
    std::function<Rot3(std::size_t)> frame_at = [n](auto i) {
      return helix_frame(i, n);
    };
    auto simulator = e::make_simulator<>();
    using Rod = e::cosserat_rod::CosseratRod;
    using Init = e::cosserat_rod::UserDefinedCosseratRodInitializer<
        decltype(position_at), decltype(frame_at)>;
    auto material =
        e::create_material(80., .24, 5e8, 8e7, 200., 1e-10, 1e-10, .1, .1);
    Init init{Init::NElement{n},
              Init::Material{material},
              Init::Radius{.005},
              Init::Position{position_at},
              Init::Director{frame_at},
              Init::ForceDampingRate{1e-16},
              Init::TorqueDampingRate{1e-16}};
    auto ref = simulator->emplace_back<Rod>(init.initialize<Rod>());
    simulator->finalize();
    auto rod = ref.get();
    e::get<e::tags::ReferenceCurvature>(rod) = e::get<e::tags::Curvature>(rod);
    e::Time time{0.};
    e::TimeDelta delta{dt};
    e::timestepper::PositionVerlet stepper{};
    double axial_force = 0., axial_torque = 0.;
    // Install the two welded poses at the force-evaluation midpoint. Endpoint
    // drift/kick from the unconstrained rod is discarded; its constrained
    // translational and rotary inertia is represented in the specified body.
    const Vec3 top = position_at(0), bottom = position_at(n);
    const Rot3 top_frame = frame_at(0), bottom_frame = frame_at(n - 1);
    auto impose_welds = [&](double z, double phi) {
      double c = std::cos(phi), s = std::sin(phi);
      Rot3 rotation{{c, -s, 0.}, {s, c, 0.}, {0., 0., 1.}};
      Vec3 arm = rotation * bottom;
      e::position(rod, 0) = top;
      e::director(rod, 0) = top_frame;
      e::position(rod, n) = arm + Vec3{0., 0., z};
      e::director(rod, n - 1) = bottom_frame * blaze::trans(rotation);
      for (auto node : {std::size_t{0}, n})
        e::velocity(rod, node) = 0.;
      for (auto elem : {std::size_t{0}, n - 1})
        e::angular_velocity(rod, elem) = 0.;
      return arm;
    };
    auto step = [&](double z, double phi) {
      Vec3 arm = impose_welds(z, phi);
      simulator->step(stepper, time, delta);
      Vec3 f = rod.get_internal_loads(n);
      Vec3 m = rod.get_internal_torques(n - 1);
      Vec3 axis_local = bottom_frame * Vec3{0., 0., 1.};
      axial_force = f[2];
      axial_torque = arm[0] * f[1] - arm[1] * f[0] + blaze::dot(axis_local, m);
    };
    // Displacement-controlled static calibration and initialization. Ramp the
    // end pose smoothly, then remove the remaining vibration by velocity decay.
    const auto settling_steps = std::llround(.3 / dt);
    const double velocity_decay = std::exp(-150. * dt);
    for (long long i = 1; i <= settling_steps; ++i) {
      double u = std::min(1., i / (.15 * settling_steps));
      double ramp = u * u * (3. - 2. * u);
      step(ramp * held_z, ramp * held_phi);
      e::velocity(rod) *= velocity_decay;
      e::angular_velocity(rod) *= velocity_decay;
    }
    e::velocity(rod) = 0.;
    e::angular_velocity(rod) = 0.;
    std::ofstream out(argv[5]);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out << std::setprecision(17)
        << "t,z,phi,Fz,Mz,rod_kinetic,rod_elastic,body_kinetic,gravity_"
           "potential\n";
    std::ofstream centerline;
    if (argc == 9) {
      centerline.exceptions(std::ios::badbit | std::ios::failbit);
      centerline.open(argv[8]);
      centerline << std::setprecision(17) << "t,node,x,y,z\n";
    }
    double z = held_z, phi = held_phi, v = 0., omega = 0.;
    for (long long i = 0, stop = std::llround(duration / dt); i <= stop; ++i) {
      if (i % stride == 0) {
        // Evaluate the library energy at full-step positions and directors.
        // The two constrained end nodes and frames carry no independent
        // inertia.
        impose_welds(z, phi);
        e::cosserat_rod::compute_shear_strains(rod);
        e::cosserat_rod::compute_curvature(rod);
        double rod_kinetic = e::compute_translational_energy(rod) +
                             e::compute_rotational_energy(rod);
        double rod_elastic =
            e::compute_bend_energy(rod) + e::compute_shear_energy(rod);
        out << i * dt << ',' << z << ',' << phi << ',' << axial_force << ','
            << axial_torque << ',' << rod_kinetic << ',' << rod_elastic << ','
            << .5 * (mass * v * v + inertia * omega * omega) << ','
            << -mass * gravity * z << '\n';
      }
      if (centerline.is_open() && i % (5 * stride) == 0) {
        for (std::size_t j = 0; j <= n; ++j) {
          Vec3 x = e::position(rod, j);
          centerline << i * dt << ',' << j << ',' << x[0] << ',' << x[1] << ','
                     << x[2] << '\n';
        }
      }
      if (i == stop)
        break;
      z += .5 * dt * v;
      phi += .5 * dt * omega;
      step(z, phi);
      v += dt * (axial_force / mass + gravity);
      omega += dt * axial_torque / inertia;
      z += .5 * dt * v;
      phi += .5 * dt * omega;
    }
  }

}  // namespace
int main(int argc, char** argv) {
  try {
    run(argc, argv);
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
  return 0;
}
