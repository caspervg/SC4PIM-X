import type {SidebarsConfig} from '@docusaurus/plugin-content-docs';

const sidebars: SidebarsConfig = {
  manualSidebar: [
    'intro',
    {
      type: 'category',
      label: 'Getting Started',
      collapsed: false,
      items: [
        'getting-started/startup-configuration',
        'getting-started/main-window',
      ],
    },
    {
      type: 'category',
      label: 'Creating & Modding Lots',
      collapsed: false,
      items: [
        'lots/growable-lots',
        'lots/ploppable-lots',
        'lots/convert-lot-and-building',
        'lots/editing-properties',
        'lots/props-and-families',
      ],
    },
    {
      type: 'category',
      label: 'Lot Editor (LE-X)',
      collapsed: false,
      items: [
        'lot-editor/overview',
        'lot-editor/catalog-and-plopping',
        'lot-editor/lot-properties-and-transit',
        'lot-editor/preview-and-context',
        'lot-editor/shortcuts',
      ],
    },
    {
      type: 'category',
      label: 'Network Lots (T21)',
      collapsed: false,
      items: [
        't21/overview',
        't21/game-rules',
        't21/t21-editor',
        't21/t21-properties',
        't21/tiles-and-picks',
        't21/new-and-copy',
        't21/recipes',
        't21/jondor-comparison',
      ],
    },
    {
      type: 'category',
      label: 'Advanced Tools',
      collapsed: false,
      items: [
        'tools/submenus',
        'tools/dependencies',
        'tools/icon-maker',
      ],
    },
    {
      type: 'category',
      label: 'Reference',
      collapsed: false,
      items: [
        'reference/feature-index',
        'reference/settings-file',
        'reference/glossary',
        'reference/troubleshooting',
      ],
    },
  ],
};

export default sidebars;
