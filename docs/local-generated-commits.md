# Review generated local commit messages

The shared Git writer derives new automated commit subjects from the approved public component paths. The message names the operation and component, and the body gives the exact reviewed paths. The writer uses the same canonical author and committer for a local export branch and a working checkout. Export still follows the separate approval and remote publication procedures.

DreamOn records the full approved message before writing the commit. During recovery it checks the actual full message, parent, exact staged scope and tree against the effect receipt. A changed message, including a changed trailer, leaves the earlier effect available for inspection. Recovery can still match older generated subjects against their historical commit and patch. The writer warns about the form and the text of each new message, and the commit goes on. An export branch still refuses a private message.
