import { useEffect, useRef, useState } from 'react'
import {
  Box, Button, FormControl, FormHelperText, FormLabel, Heading, HStack, Image, Input, Select,
  SimpleGrid, Stack, Text, useToast, Badge,
} from '@chakra-ui/react'
import { useNavigate } from 'react-router-dom'
import { api, label } from '../api.js'

// Two modes:
//  - batch: drop many fronts at once, one item each (singles)
//  - single: one item with front + back (covers, packs: the back carries pack numbers/addresses)
export default function Upload() {
  const toast = useToast()
  const nav = useNavigate()
  const [meta, setMeta] = useState(null)
  const [albums, setAlbums] = useState([])
  const [kind, setKind] = useState('stamp')
  const [albumId, setAlbumId] = useState('')
  const [files, setFiles] = useState([])
  const [back, setBack] = useState(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(0)
  const dropRef = useRef()
  const cameraRef = useRef()
  const galleryRef = useRef()
  const backCameraRef = useRef()
  const backGalleryRef = useRef()

  // Camera adds one photo at a time, so in batch mode you can shoot several in a row
  const addFronts = (list) => {
    const imgs = [...list].filter((f) => f.type.startsWith('image/'))
    setFiles((f) => (wantsBack ? imgs.slice(0, 1) : [...f, ...imgs]))
  }

  useEffect(() => { api.meta().then(setMeta); api.albums().then(setAlbums) }, [])

  const wantsBack = ['presentation_pack', 'fdc', 'phq_card', 'cover'].includes(kind)

  const onDrop = (e) => {
    e.preventDefault()
    const dropped = [...e.dataTransfer.files].filter((f) => f.type.startsWith('image/'))
    setFiles((f) => (wantsBack ? dropped.slice(0, 1) : [...f, ...dropped]))
  }

  const submit = async () => {
    if (!files.length) return
    setBusy(true); setDone(0)
    const created = []
    for (const front of files) {
      try {
        created.push(await api.upload({ front, back: wantsBack ? back : null, kind, albumId }))
      } catch (e) {
        toast({ status: 'error', title: `${front.name}: ${e.message}` })
      }
      setDone((d) => d + 1)
    }
    setBusy(false)
    if (created.length === 1) nav(`/items/${created[0].id}`)
    else if (created.length) { toast({ status: 'success', title: `${created.length} items added; identifying in background` }); nav('/') }
  }

  return (
    <Stack spacing={5} maxW="3xl">
      <Heading size="md">Add items</Heading>

      <HStack align="end" spacing={4}>
        <FormControl>
          <FormLabel>What is it?</FormLabel>
          <Select value={kind} onChange={(e) => { setKind(e.target.value); setFiles([]); setBack(null) }}>
            {meta?.kinds.map((k) => <option key={k} value={k}>{label(k)}</option>)}
          </Select>
        </FormControl>
        <FormControl>
          <FormLabel>Album</FormLabel>
          <Select placeholder="Unfiled" value={albumId} onChange={(e) => setAlbumId(e.target.value)}>
            {albums.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select>
        </FormControl>
      </HStack>

      {/* Hidden inputs: "capture" opens the rear camera directly on phones; the gallery one doesn't */}
      <input ref={cameraRef} type="file" accept="image/*" capture="environment" hidden
        onChange={(e) => { addFronts(e.target.files); e.target.value = '' }} />
      <input ref={galleryRef} type="file" accept="image/*" multiple={!wantsBack} hidden
        onChange={(e) => { addFronts(e.target.files); e.target.value = '' }} />

      <Box ref={dropRef} borderWidth="2px" borderStyle="dashed" borderRadius="md" p={6} textAlign="center"
        onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
        <Text mb={3}>{wantsBack ? 'Front of the item' : 'One item per photo'}</Text>
        <HStack justify="center" spacing={3}>
          <Button colorScheme="brand" onClick={() => cameraRef.current.click()}>📷 Take photo</Button>
          <Button variant="outline" onClick={() => galleryRef.current.click()}>Choose from gallery</Button>
        </HStack>
        <Text fontSize="xs" color="gray.500" mt={3}>
          {wantsBack ? '' : 'Take several photos in a row; each becomes its own item. '}
          On a computer you can also drag images here. Plain dark background, daylight, no flash, phone flat above the stamp.
        </Text>
      </Box>

      {wantsBack && (
        <FormControl>
          <FormLabel>Back image (optional)</FormLabel>
          <input ref={backCameraRef} type="file" accept="image/*" capture="environment" hidden
            onChange={(e) => { setBack(e.target.files[0] || null); e.target.value = '' }} />
          <input ref={backGalleryRef} type="file" accept="image/*" hidden
            onChange={(e) => { setBack(e.target.files[0] || null); e.target.value = '' }} />
          <HStack>
            <Button size="sm" onClick={() => backCameraRef.current.click()}>📷 Take photo</Button>
            <Button size="sm" variant="outline" onClick={() => backGalleryRef.current.click()}>Choose from gallery</Button>
            {back && (
              <HStack>
                <Image src={URL.createObjectURL(back)} h="40px" alt="" />
                <Badge cursor="pointer" onClick={() => setBack(null)}>✕</Badge>
              </HStack>
            )}
          </HStack>
          <FormHelperText>The back of packs carries the pack number; FDC backs often carry cachet details.</FormHelperText>
        </FormControl>
      )}

      {files.length > 0 && (
        <SimpleGrid columns={{ base: 4, md: 8 }} spacing={2}>
          {files.map((f, i) => (
            <Box key={i} position="relative">
              <Image src={URL.createObjectURL(f)} h="80px" objectFit="contain" alt="" />
              <Badge position="absolute" top={0} right={0} cursor="pointer"
                onClick={() => setFiles(files.filter((_, j) => j !== i))}>✕</Badge>
            </Box>
          ))}
        </SimpleGrid>
      )}

      <HStack>
        <Button colorScheme="brand" onClick={submit} isDisabled={!files.length} isLoading={busy}
          loadingText={`Uploading ${done}/${files.length}`}>
          Upload {files.length > 1 ? `${files.length} items` : ''}
        </Button>
        {meta && <Text fontSize="sm" color="gray.500">Identifier: {meta.vision_provider}</Text>}
      </HStack>
    </Stack>
  )
}
