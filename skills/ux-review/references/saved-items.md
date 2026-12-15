# Reviewing saved items

Use these cases when a change affects saved items or the way users find them.

## Find the saved item after it changes

Save an item, rename it through a supported path, then look it up again from
each affected surface. Confirm the displayed name and search results identify
the same item and that opening it reaches the intended destination. Verify
after reload if one surface uses stored metadata. Include automatic renames
when they use a different path from manual ones. If a stale label is present
on the base, report it as a baseline issue unless the requested change is
meant to fix it.

## Follow links from different entry points

Open the same saved item from its list and any affected shortcut, such as
a command palette or home card. Check the destination and the relevant
record, grouping or filter context. In previews, check whether a link drops
a feature-flag override required to reach the changed experience. Report
a preview-only coverage gap separately from a production navigation defect.

## Find and configure groups

With several saved-item types, check that each item appears in the expected
group and that two similarly named items in different groups are distinguishable.
Set up several populated groups and one empty group. Hide a populated group,
reload and return to the surface. Confirm the saved preference still applies
and can be reversed. Check what happens when every group is hidden or selected
groups have no items. Distinguish hidden groups from removed saved items. If
the preference is meant to be browser-local, check the same browser before
testing a clean profile for defaults.
