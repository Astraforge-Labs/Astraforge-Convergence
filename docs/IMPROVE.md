# From feedback to a change, with an AI model

This part is optional and off. Set `ASTRAFORGE_IMPROVE=on` and restart to get the tab **Administration, Improve** for administrators. Without it, every request to it is refused.

| Step | Who does it | What a model sees |
| --- | --- | --- |
| 1. Sort new feedback | A model | Titles and texts of feedback. It may only answer with an area, a size and a similar entry |
| 2. Write a specification | A person, or a model as a draft | The chosen feedback |
| 3. Approve the specification and choose the files | A person | Nothing |
| 4. Build the change | A model | The approved text and the chosen files, never the feedback |
| 5. Run all tests | Another computer, without network and keys | Nothing |
| 6. Review | Two people | Nothing |
| 7. Take the patch and open a pull request | A person | Nothing |

There is no step that merges or releases. A token cannot do any step.

## On a schedule

Choose **On a schedule** to let AstraForge do three things by itself. All are off at first.

| Step | When |
| --- | --- |
| Sort new feedback | Every day |
| Draft a specification for the wish with the most votes, from three votes on | One a day, and none while five drafts wait for a person |
| Collect ideas for the [security lab](../lab/README.md) | Every week. The model sees only the list of routes |

The schedule uses the model right of the person who saved it, and the monthly limit. It can approve, build, test and review nothing.

## Why it is built like this

Anyone can write feedback, so it can hold orders for an AI model. Such orders end at step 3, when a person reads the text that will be used. Read a drafted specification carefully: that is the one place where a planted sentence could get through.

Files that hold sign-in, permissions, keys, the history or this pipeline cannot be chosen. People change them.

## Run the tests

Use a Linux computer that holds no keys and no other work, for example a new virtual machine. Copy the same version of the source there.

```
python -m astraforge improve change.json result.json
```

The command puts the change into a copy, cuts off the network, hides home folders and settings, and runs all tests. Then add `result.json` on the page. A result counts only for exactly that change.

The isolation uses namespaces of the Linux kernel. It stops accidents and simple attacks. It is not a virtual machine, which is why the computer should hold nothing else.

## Spending

Sorting, drafts and builds share a limit for each month, 300,000 tokens at first. A step that could go over the limit does not start.
