import '@fontsource/vazirmatn/400.css';
import '@fontsource/vazirmatn/600.css';
import '@fontsource/vazirmatn/700.css';
import '@fontsource/vazirmatn/800.css';
import './styles/arena.css';
import './styles/games.css';

import { render } from 'preact';
import { App } from './App';

render(<App />, document.getElementById('app')!);
