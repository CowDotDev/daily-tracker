# If something leaks

1. **Rotate or revoke** the secret at once. Assume it has been copied: rewriting
   history does not recall clones or forks.
2. Remove it from history (`git filter-repo`), force-push with branch protection
   relaxed for that push only, and delete affected releases and workflow runs.
3. Ask GitHub Support to purge cached views and pull request refs if needed.
4. Add the term or pattern to the private denylist or `.gitleaks.toml`, and add a
   regression test.

For non-secret context, such as an internal project name, do steps 2 to 4.
