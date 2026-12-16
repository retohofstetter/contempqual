const iconPaths = {
  analysis: "<circle cx='10.5' cy='10.5' r='7.5'/><path d='m16 16 5 5'/>",
  upload: "<path d='M5 3h9l5 5v13H5zM14 3v6h5M12 18v-7m-3 3 3-3 3 3'/>",
  people: "<circle cx='9' cy='7' r='4'/><path d='M2 21v-2a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v2M16 4a4 4 0 0 1 0 7m2 3a6 6 0 0 1 4 6v1'/>",
  twin: "<circle cx='8' cy='8' r='4'/><path d='M2 20a6 6 0 0 1 12 0M16 4a4 4 0 0 1 0 8m0 2a6 6 0 0 1 6 6'/>",
  ggt: "<circle cx='12' cy='5' r='3'/><circle cx='5' cy='18' r='3'/><circle cx='19' cy='18' r='3'/><path d='M12 8v4H5v3m7-3h7v3'/>",
  writer: "<path d='M4 20h16M5 15l1-4 9-9 4 4-9 9-5 1zm8-11 4 4'/>",
  desk: "<rect x='3' y='4' width='18' height='16' rx='2'/><path d='M3 9h18M9 9v11'/>",
  team: "<circle cx='12' cy='5' r='2'/><circle cx='5' cy='18' r='2'/><circle cx='19' cy='18' r='2'/><path d='M12 7v5M5 16v-4h14v4'/>",
  sources: "<path d='M4 4h4v16H4zM10 4h4v16h-4zM16 5l3-1 3 15-3 1z'/>",
  journal:
    "<rect x='5' y='3' width='15' height='18' rx='2'/><path d='M9 3v18m3-12h5m-5 4h5'/>",
  framework:
    "<rect x='9' y='3' width='6' height='5' rx='1'/><rect x='2' y='16' width='6' height='5' rx='1'/><rect x='16' y='16' width='6' height='5' rx='1'/><path d='M12 8v4M5 16v-4h14v4'/>",
  curator: "<path d='m3 7 9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4'/>",
  scout: "<circle cx='10' cy='10' r='6'/><path d='m15 15 5 5M7 10h6m-3-3v6'/>",
  coder: "<path d='m8 5-5 7 5 7m8-14 5 7-5 7m-5-1 2-12'/>",
  comparator: "<path d='M4 5v14m0-11h6l3 4h7m-16 4h6l3-4m4-3 3 3-3 3'/>",
  theorist: "<path d='M8 15c-4-5 0-11 4-11s8 6 4 11l-2 2h-4zM10 20h4'/>",
  critic: "<path d='m12 3 8 3v6c0 4-4 7-8 9-4-2-8-5-8-9V6zM12 8v5m0 3h.01'/>",
  designer: "<path d='m3 17 11-11 4 4L7 21H3zm10-10 4 4m1-8 3 3-2 2'/>",
  induction: "<path d='M4 19h16M12 16V4m-5 5 5-5 5 5'/>",
  contrast: "<path d='M12 21v-7L4 6m0 6V6h6m2 8 8-8m-6 0h6v6'/>",
  lens: "<circle cx='9' cy='12' r='7'/><circle cx='15' cy='12' r='7'/>",
  folder: "<path d='M3 7V5h7l2 2h9v12H3z'/>",
  down: "<path d='M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4'/>",
  arrow: "<path d='M4 12h15m-6-6 6 6-6 6'/>",
  chev: "<path d='m9 5 7 7-7 7'/>",
  plus: "<path d='M12 5v14m-7-7h14'/>",
  close: "<path d='m5 5 14 14M19 5 5 19'/>",
  send: "<path d='M12 20V4m-6 6 6-6 6 6'/>",
  menu: "<path d='M3 6h18M3 12h18M3 18h18'/>",
  bubble: "<path d='M3 4h18v12H9l-5 4v-4H3z'/>",
  file: "<path d='M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h6'/>",
  check: "<path d='m4 12 5 5L20 6'/>",
  clock: "<circle cx='12' cy='12' r='9'/><path d='M12 7v6l4 2'/>",
  link: "<path d='m9 15 6-6m-4-2 2-2a4 4 0 0 1 6 6l-2 2m-4 4-2 2a4 4 0 0 1-6-6l2-2'/>",
};
function icon(name) {
  return (
    '<svg aria-hidden="true" viewBox="0 0 24 24" class="icon">' +
    (iconPaths[name] || iconPaths.file) +
    "</svg>"
  );
}
