import { createRoot } from 'react-dom/client'
import { Theme } from '@radix-ui/themes'
import '@fontsource-variable/inter/index.css'
import '@radix-ui/themes/styles.css'
import './style.css'
import { Dashboard } from './Dashboard'
import { sample } from './sample'

createRoot(document.getElementById('root')!).render(
  <Theme accentColor="iris" grayColor="slate" radius="medium">
    <Dashboard jobs={sample} />
  </Theme>,
)
