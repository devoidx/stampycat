import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ChakraProvider, extendTheme } from '@chakra-ui/react'
import App from './App.jsx'

const theme = extendTheme({
  config: { initialColorMode: 'system', useSystemColorMode: true },
  fonts: { heading: 'Georgia, serif' },
  colors: {
    brand: {
      50: '#fbeaea', 100: '#f2c6c6', 200: '#e59c9c', 300: '#d77272', 400: '#c94848',
      500: '#a52a2a', 600: '#842121', 700: '#631919', 800: '#421010', 900: '#210808',
    },
  },
})

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ChakraProvider theme={theme}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ChakraProvider>
  </React.StrictMode>,
)
