import { useEffect, useState } from 'react'
import { Box, Container, Flex, Heading, HStack, Button, Link, Text, useColorMode, IconButton } from '@chakra-ui/react'
import { api } from './api.js'
import { Link as RouterLink, Route, Routes } from 'react-router-dom'
import Collection from './pages/Collection.jsx'
import Upload from './pages/Upload.jsx'
import ItemDetail from './pages/ItemDetail.jsx'
import ColnectPage from './pages/ColnectPage.jsx'

export default function App() {
  const { colorMode, toggleColorMode } = useColorMode()
  const [meta, setMeta] = useState(null)
  useEffect(() => { api.meta().then(setMeta).catch(() => {}) }, [])
  return (
    <Box minH="100vh">
      <Box as="header" borderBottomWidth="1px" py={3}>
        <Container maxW="7xl">
          <Flex align="center" justify="space-between">
            <Heading size="md" as={RouterLink} to="/">StampyCat</Heading>
            <HStack>
              <Button as={RouterLink} to="/" variant="ghost" size="sm">Album</Button>
              {meta?.colnect_enabled && <Button as={RouterLink} to="/colnect" variant="ghost" size="sm">Colnect</Button>}
              <Button as={RouterLink} to="/upload" colorScheme="brand" size="sm">Add items</Button>
              <IconButton size="sm" variant="ghost" aria-label="Toggle colour mode"
                onClick={toggleColorMode} icon={<span>{colorMode === 'dark' ? '☀' : '☾'}</span>} />
            </HStack>
          </Flex>
        </Container>
      </Box>
      <Container maxW="7xl" py={6}>
        <Routes>
          <Route path="/" element={<Collection />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/items/:id" element={<ItemDetail />} />
          <Route path="/colnect" element={<ColnectPage />} />
        </Routes>
      </Container>
      {meta?.colnect_enabled && (
        <Box as="footer" borderTopWidth="1px" py={3} mt={8}>
          <Container maxW="7xl">
            <Text fontSize="xs" color="gray.500">
              <Link href="https://colnect.com/en/stamps" isExternal>{meta.colnect_attribution}</Link>
            </Text>
          </Container>
        </Box>
      )}
    </Box>
  )
}
