"use strict";

function validTargetOptions(items) {
  if (!Array.isArray(items)) {
    return [];
  }
  return items.filter((item) => typeof item?.id === "string" && typeof item.name === "string");
}

function renderTargetOptions(select, items, selectedId, unavailableLabel) {
  select.replaceChildren();
  for (const item of items) {
    select.append(new Option(item.name, item.id));
  }
  select.disabled = items.length === 0;
  if (!selectedId) {
    return;
  }

  // Keep the first real option selectable even when it is the only alternative.
  select.value = selectedId;
  if (select.selectedIndex === -1) {
    const unavailable = new Option(unavailableLabel, selectedId);
    unavailable.disabled = true;
    unavailable.selected = true;
    select.prepend(unavailable);
  }
}

function targetWarning(select, name, emptyMessage) {
  if (select.disabled) {
    return emptyMessage;
  }
  if (select.selectedOptions[0]?.disabled) {
    return `The saved ${name} is unavailable. Choose another ${name} or wait for it to return.`;
  }
  return "";
}
