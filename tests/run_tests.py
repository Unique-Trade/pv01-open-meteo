import sys,types,unittest
from pathlib import Path
root=Path(__file__).parents[1]/'custom_components'/'pv01_local'
package=types.ModuleType('pv01_local');package.__path__=[str(root)];sys.modules['pv01_local']=package
unittest.main(module=None,argv=['unittest','discover','-s',str(Path(__file__).parent),'-v'])
