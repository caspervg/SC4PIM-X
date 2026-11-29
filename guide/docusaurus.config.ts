import {themes as prismThemes} from 'prism-react-renderer';
import type {Config} from '@docusaurus/types';
import type * as Preset from '@docusaurus/preset-classic';

const config: Config = {
  title: 'SC4PIM-X User Guide',
  tagline: 'User Guide for SimCity 4 Plugin Manager Extended & Lot Editor',
  favicon: 'img/favicon.ico',

  url: 'https://caspervg.github.io',
  baseUrl: '/SC4PIM-X/',

  organizationName: 'caspervg',
  projectName: 'SC4PIM-X',
  trailingSlash: false,

  onBrokenLinks: 'throw',
  markdown: {
    hooks: {
      onBrokenMarkdownLinks: 'warn',
    },
  },

  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
  },

  presets: [
    [
      'classic',
      {
        docs: {
          routeBasePath: '/',
          sidebarPath: './sidebars.ts',
          editUrl: 'https://github.com/caspervg/SC4PIM-X/tree/main/guide/',
        },
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  themeConfig: {
    image: 'img/logo.png',
    colorMode: {
      defaultMode: 'light',
      respectPrefersColorScheme: true,
    },
    navbar: {
      title: 'SC4PIM-X User Guide',
      style: 'dark',
      logo: {
        alt: 'SC4PIM-X Logo',
        src: 'img/logo.png',
      },
      items: [
        {
          type: 'docSidebar',
          sidebarId: 'manualSidebar',
          position: 'left',
          label: 'User Guide',
        },
        {
          to: '/lot-editor/shortcuts',
          label: 'Shortcuts',
          position: 'left',
        },
        {
          href: 'https://github.com/caspervg/SC4PIM-X/releases',
          label: 'Releases',
          position: 'right',
        },
        {
          href: 'https://github.com/caspervg/SC4PIM-X',
          label: 'GitHub',
          position: 'right',
        },
      ],
    },
    footer: {
      style: 'dark',
      links: [
        {
          title: 'User Guide',
          items: [
            {label: 'Getting Started', to: '/'},
            {label: 'Creating Lots', to: '/lots/growable-lots'},
            {label: 'Lot Editor (LE-X)', to: '/lot-editor/overview'},
            {label: 'Advanced Tools', to: '/tools/submenus'},
          ],
        },
        {
          title: 'Project',
          items: [
            {label: 'GitHub Repository', href: 'https://github.com/caspervg/SC4PIM-X'},
            {label: 'Latest Releases', href: 'https://github.com/caspervg/SC4PIM-X/releases'},
            {label: 'Issue Tracker', href: 'https://github.com/caspervg/SC4PIM-X/issues'},
          ],
        },
      ],
      copyright: `SC4PIM-X User Guide · Community preservation & modernization of wouanagaine's SC4PIM-X.`,
    },
    prism: {
      theme: prismThemes.github,
      darkTheme: prismThemes.dracula,
    },
  } satisfies Preset.ThemeConfig,
};

export default config;
