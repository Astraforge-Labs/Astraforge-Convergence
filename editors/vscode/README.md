# AstraForge Convergence for Visual Studio Code

Shows the open security issues of the repository in the code, your tickets in the side bar, and says whether a fix on your branch worked.

It needs an AstraForge **server** (the personal edition has no sign-in for other programs).

1. Run **AstraForge: Sign in** and enter the address of your server.
2. Confirm the code in your browser. Your password never goes into the editor.
3. Open a folder with a Git repository that AstraForge has scanned.

**AstraForge: Check my fix on this branch** compares the newest scan of your branch with the newest scan of the main branch. Without a complete comparison it never says that something is fixed.

The token lasts 30 days, can read issues and tickets only, and is kept in the secret storage of Visual Studio Code. It goes to your server and nowhere else.

## Build

```
npm test
npm run package
```

This makes `astraforge.vsix`. Install it with **Extensions, Install from VSIX**. It is not published in the Marketplace.
