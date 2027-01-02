# The 3D library of the robot

The robot on the home page needs a part of [three.js](https://threejs.org) (MIT). `three.js` in this folder names the parts. Nothing was changed in them.

To make the file again, or to move to a newer version:

```
npm install --no-save three@0.188.0 esbuild@0.28.2
npx esbuild three.js --bundle --minify --format=esm --legal-comments=none --charset=ascii --outfile=three.min.js
```

Put the first line of `astraforge/web/vendor/three-0.188.0.js` above the result, and save it there. The file name holds the version, because browsers keep the file. `tests/test_robot.py` holds its checksum.
