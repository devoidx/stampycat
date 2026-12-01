import { Box, Container, Flex, Heading, HStack, Button, useColorMode, IconButton } from '@chakra-ui/react'
import { Link as RouterLink, Route, Routes } from 'react-router-dom'
import Collection from './pages/Collection.jsx'
import Upload from './pages/Upload.jsx'
import ItemDetail from './pages/ItemDetail.jsx'

export default function App() {
  const { colorMode, toggleColorMode } = useColorMode()
  return (
    <Box minH="100vh">
      <Box as="header" borderBottomWidth="1px" py={3}>
        <Container maxW="7xl">
          <Flex align="center" justify="space-between">
            <Heading size="md" as={RouterLink} to="/">StampyCat</Heading>
            <HStack>
              <Button as={RouterLink} to="/" variant="ghost" size="sm">Album</Button>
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
        </Routes>
      </Container>
    </Box>
  )
}
