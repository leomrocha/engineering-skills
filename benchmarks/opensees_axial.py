"""Replay a synthetic uniaxial elastic bar against PL/(AE) in N and mm."""
import json
from math import isclose
from importlib.metadata import version
import openseespy.opensees as ops

def simulate():
    length_mm, area_mm2, modulus_mpa, load_n = 1000., 100., 200000., 10000.
    ops.wipe()
    ops.model('basic', '-ndm', 2, '-ndf', 2)
    ops.node(1, 0., 0.)
    ops.node(2, length_mm, 0.)
    ops.fix(1, 1, 1)
    ops.fix(2, 0, 1)
    ops.uniaxialMaterial('Elastic', 1, modulus_mpa)
    ops.element('Truss', 1, 1, 2, area_mm2, 1)
    ops.timeSeries('Linear', 1)
    ops.pattern('Plain', 1, 1)
    ops.load(2, load_n, 0.)
    ops.system('BandGeneral')
    ops.numberer('Plain')
    ops.constraints('Plain')
    ops.integrator('LoadControl', 1.)
    ops.algorithm('Linear')
    ops.analysis('Static')
    if ops.analyze(1) != 0:
        raise RuntimeError('OpenSees failed its one-step static analysis')
    actual = ops.nodeDisp(2, 1)
    ops.reactions()
    reaction = ops.nodeReaction(1, 1)
    expected = load_n * length_mm / (area_mm2 * modulus_mpa)
    if not isclose(actual, expected, abs_tol=1e-10) or not isclose(reaction,-load_n,abs_tol=1e-6):
        raise ValueError((actual, reaction))
    return dict(engine=ops.version(), python_package=version('openseespy'), expected_displacement_mm=expected,
                computed_displacement_mm=actual, support_reaction_N=reaction, result='PASS')

if __name__ == '__main__':
    print(json.dumps(simulate(),sort_keys=True))
