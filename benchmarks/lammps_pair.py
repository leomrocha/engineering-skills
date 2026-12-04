"""Zero-step synthetic two-particle check, in reduced Lennard-Jones units."""
from importlib.metadata import version
import json
import math
from lammps import lammps

def simulate():
    solver = lammps(cmdargs=['-screen', 'none', '-log', 'none'])
    try:
        solver.commands_string("""
units lj
atom_style atomic
boundary f f f
region box block 0 8 0 8 0 8
create_box 1 box
create_atoms 1 single 3 4 4
create_atoms 1 single 4.5 4 4
mass 1 1
pair_style lj/cut 2.5
pair_coeff 1 1 1 1
pair_modify shift no tail no
thermo_style custom step pe
thermo_modify norm no
run 0
""")
        expected = 4 * ((1/1.5)**12 - (1/1.5)**6)
        actual = solver.get_thermo('pe')
        if not math.isclose(actual,expected,rel_tol=1e-12):
            raise ValueError((actual,expected))
        return dict(engine=solver.version(),python_package=version('lammps'),
                    potential_energy_over_epsilon=actual,expected=expected,result='PASS')
    finally:
        solver.close()

if __name__=='__main__':
    print(json.dumps(simulate(),sort_keys=True))
